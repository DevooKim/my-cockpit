# 맥에서 미디어를 재생하고 있는 앱 전부를 조회하고 조작한다. mac_control.py가 /usr/bin/ruby로 실행한다.
#
#   media.rb list                 재생 앱 목록(JSON): 제목, 가수, 재생 여부, 그림 유무
#   media.rb art <bundle id>      그 앱의 그림(base64 JSON)
#   media.rb send <bundle id> N   그 앱에 명령 전송 (2 재생/일시 정지, 4 다음, 5 이전)
#
# macOS는 일반 프로세스의 MediaRemote(비공개 프레임워크) 접근을 막지만, 시스템에 들어 있는
# /usr/bin/ruby는 허용된다. 그래서 반드시 시스템 Ruby로 실행해야 하고, macOS가 바뀌면 깨질 수 있다.
require 'fiddle'
require 'json'
include Fiddle

MR   = Fiddle.dlopen('/System/Library/PrivateFrameworks/MediaRemote.framework/MediaRemote')
SYS  = Fiddle.dlopen('/usr/lib/libSystem.B.dylib')
CF   = Fiddle.dlopen('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
OBJC = Fiddle.dlopen('/usr/lib/libobjc.A.dylib')

P = TYPE_VOIDP
SEND   = OBJC['objc_msgSend']
MSG0   = Function.new(SEND, [P, P], P)
MSG1   = Function.new(SEND, [P, P, P], P)
MSG2   = Function.new(SEND, [P, P, P, P], P)
MSG3   = Function.new(SEND, [P, P, P, P, P], P)
MSGINT = Function.new(SEND, [P, P], TYPE_INT)
MSGCMD = Function.new(SEND, [P, P, TYPE_INT, P, TYPE_INT, P, P], P)
SEL    = Function.new(OBJC['sel_registerName'], [P], P)
CLS    = Function.new(OBJC['objc_getClass'], [P], P)
RETAIN = Function.new(CF['CFRetain'], [P], P)
RUN    = Function.new(CF['CFRunLoopRunInMode'], [P, TYPE_DOUBLE, TYPE_CHAR], TYPE_INT)
MODE   = Pointer.new(CF['kCFRunLoopDefaultMode']).ptr
MAIN_QUEUE = SYS['_dispatch_main_q']

def nil_obj?(o) o.nil? || o.null? end
def call0(o, name) MSG0.call(o, SEL.call(name)) end
def nsstring(s) MSG1.call(CLS.call('NSString'), SEL.call('stringWithUTF8String:'), s) end
def str(o)
  return nil if nil_obj?(o)
  c = call0(call0(o, 'description'), 'UTF8String')
  c.null? ? nil : c.to_s.force_encoding('UTF-8')
end

# Ruby 블록을 Objective-C 블록으로 감싼다. 콜백 인자는 최대 두 개(포인터 크기)까지 받는다.
KEEP = []
BLOCK_DESCRIPTOR = [0, 32].pack('Q2')
def objc_block(&body)
  closure = Closure::BlockCaller.new(TYPE_VOID, [P, P, P]) { |_block, a, b| body.call(a, b) }
  literal = [SYS['_NSConcreteGlobalBlock'].to_i, 1 << 28, 0, closure.to_i, Pointer[BLOCK_DESCRIPTOR].to_i].pack('QiiQQ')
  KEEP << closure << literal
  Pointer[literal]
end

# 콜백은 메인 큐로 오므로, 조건이 찰 때까지 런 루프를 돌려 준다.
def pump(seconds = 1.5)
  deadline = Time.now + seconds
  RUN.call(MODE, 0.05, 0) until yield || Time.now > deadline
end

def clients
  found = nil
  get = Function.new(MR['MRMediaRemoteGetNowPlayingClients'], [P, P], TYPE_VOID)
  get.call(MAIN_QUEUE, objc_block { |array, _| found = nil_obj?(array) ? :none : RETAIN.call(array) })
  pump { found }
  return [] if found.nil? || found == :none
  array_items(found)
end

def request_for(client)
  origin = call0(CLS.call('MROrigin'), 'localOrigin')
  path = MSG3.call(call0(CLS.call('MRPlayerPath'), 'alloc'),
                   SEL.call('initWithOrigin:client:player:'), origin, client, nil)
  MSG1.call(call0(CLS.call('MRNowPlayingRequest'), 'alloc'), SEL.call('initWithPlayerPath:'), path)
end

def info_text(info, key)
  str(MSG1.call(info, SEL.call('objectForKey:'), nsstring('kMRMediaRemoteNowPlayingInfo' + key)))
end

# 지금 재생 위치(초). 앱은 가끔만 위치를 알려 주므로, 알려 준 시각 이후 흐른 시간을 더해 추정한다.
def current_position(info)
  number = ->(key) { MSG1.call(info, SEL.call('objectForKey:'), nsstring('kMRMediaRemoteNowPlayingInfo' + key)) }
  as_double = ->(obj, sel) { Function.new(SEND, [P, P], TYPE_DOUBLE).call(obj, SEL.call(sel)) }
  elapsed = number.('ElapsedTime')
  return nil if nil_obj?(elapsed)
  position = as_double.(elapsed, 'doubleValue')
  rate, stamp = number.('PlaybackRate'), number.('Timestamp')
  unless nil_obj?(rate) || nil_obj?(stamp)
    position += (Time.now.to_f - as_double.(stamp, 'timeIntervalSince1970')) * as_double.(rate, 'doubleValue')
  end
  position.round(1)
end

def array_items(array)
  count = Function.new(SEND, [P, P], TYPE_LONG).call(array, SEL.call('count'))
  at = Function.new(SEND, [P, P, TYPE_LONG], P)
  (0...count).map { |i| at.call(array, SEL.call('objectAtIndex:'), i) }
end

# 앱 하나의 재생 정보·재생 상태·지원 명령을 한꺼번에 요청해 둔다. 답은 콜백으로 entry에 채워진다.
def describe(client)
  request = request_for(client)
  entry = { bundle: str(call0(client, 'bundleIdentifier')), app: str(call0(client, 'displayName')),
            playing: false, commands: [], pending: 3 }
  MSG2.call(request, SEL.call('requestPlaybackStateOnQueue:completion:'), MAIN_QUEUE, objc_block { |value, _|
    entry[:playing] = value.to_i == 1
    entry[:pending] -= 1
  })
  MSG2.call(request, SEL.call('requestNowPlayingInfoOnQueue:completion:'), MAIN_QUEUE, objc_block { |info, _|
    unless nil_obj?(info)
      entry[:title] = info_text(info, 'Title')
      entry[:artist] = info_text(info, 'Artist')
      entry[:album] = info_text(info, 'Album')
      entry[:art] = !info_text(info, 'ArtworkMIMEType').nil? || !info_text(info, 'ArtworkIdentifier').nil?
      entry[:elapsed] = current_position(info)
    end
    entry[:pending] -= 1
  })
  # 그 앱이 지금 받을 수 있는 명령 번호들 (0 재생, 1 일시 정지, 2 토글, 4 다음, 5 이전 …)
  MSG2.call(request, SEL.call('requestSupportedCommandsOnQueue:completion:'), MAIN_QUEUE, objc_block { |array, _|
    unless nil_obj?(array)
      entry[:commands] = array_items(array)
                         .select { |info| MSGINT.call(info, SEL.call('isEnabled')) & 0xff != 0 }
                         .map { |info| MSGINT.call(info, SEL.call('command')) }
    end
    entry[:pending] -= 1
  })
  entry
end

def find(bundle)
  clients.find { |c| str(call0(c, 'bundleIdentifier')) == bundle } or abort("재생 앱을 찾지 못했습니다: #{bundle}")
end

case ARGV[0]
when 'list'
  entries = clients.map { |c| describe(c) }
  pump(1.0) { entries.all? { |e| e[:pending] <= 0 } }
  # macOS는 재생 명령을 '지금 재생 중'으로 잡힌 앱 하나에만 전달한다. 다른 앱을 지정해 보내도
  # 그 앱으로 가 버리므로, 어느 앱이 그 대상인지 표시해 페이지가 그 카드만 조작하게 한다.
  path = call0(CLS.call('MRNowPlayingRequest'), 'localNowPlayingPlayerPath')
  active = nil_obj?(path) ? nil : str(call0(call0(path, 'client'), 'bundleIdentifier'))
  puts JSON.generate(entries.each { |e| e.delete(:pending); e[:active] = e[:bundle] == active })
when 'art'
  request = request_for(find(ARGV[1]))
  data = nil
  MSG2.call(request, SEL.call('requestNowPlayingItemArtworkOnQueue:completion:'), MAIN_QUEUE,
            objc_block { |artwork, _| data = nil_obj?(artwork) ? :none : RETAIN.call(artwork) })
  pump { data }
  if data.nil? || data == :none
    puts JSON.generate(nil)
  else
    image = call0(data, 'imageData')
    b64 = nil_obj?(image) ? nil : str(Function.new(SEND, [P, P, TYPE_LONG], P).call(image, SEL.call('base64EncodedStringWithOptions:'), 0))
    puts JSON.generate(b64 ? { data: b64 } : nil)
  end
when 'send'
  done = false
  MSGCMD.call(request_for(find(ARGV[1])), SEL.call('sendCommand:options:appOptions:queue:completion:'),
              Integer(ARGV[2]), nil, 0, MAIN_QUEUE, objc_block { |_, _| done = true })
  pump { done }
  puts JSON.generate(sent: done)
else
  abort 'usage: media.rb list | art <bundle> | send <bundle> <command id>'
end
