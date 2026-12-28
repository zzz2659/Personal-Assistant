"""Two local WebRTC peers, virtual devices, no models or external HTTP."""
from pathlib import Path
import os
import subprocess
import tempfile
from playwright.sync_api import sync_playwright
from career_smoke import ROOT

PEER = """
const realFetch=window.fetch;
window.opened=[];
const capture=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia=async options=>{
  const stream=await capture(options);
  opened.push(...stream.getTracks());
  return stream;
};
window.fetch=async(url,opts)=>{
  if(url!='/v1/career/realtime')return realFetch(url,opts);
  const body=JSON.parse(opts.body);
  if(body.op==='preview')return Response.json({configured:true,model:'Local peer',instructions:'示例材料',ticket:'preview'});
  if(body.op==='finish'){
    if(window.failSave){window.failSave=false; return Response.json({error:'busy'},{status:409})}
    return realFetch(url,opts);
  }
  if(body.op!=='connect'||body.sdp.includes('m=video')||!body.consent)throw Error('invalid offer');
  const pc=window.peer=new RTCPeerConnection();
  const context=window.peerAudio=new AudioContext();
  const stream=context.createMediaStreamDestination().stream;
  pc.addTrack(stream.getAudioTracks()[0],stream);
  pc.ondatachannel=({channel})=>{
    window.pipe=channel;
    window.emit=e=>channel.send(JSON.stringify(e));
    channel.onmessage=({data})=>{
      if(JSON.parse(data).type!=='response.create')return;
      emit({type:'output_audio_buffer.started'});
      emit({type:'response.output_audio_transcript.done',item_id:'a',transcript:'你好，能介绍一下项目吗？'});
      emit({type:'input_audio_buffer.speech_started',item_id:'u'});
      emit({type:'output_audio_buffer.cleared'});
      emit({type:'conversation.item.input_audio_transcription.delta',item_id:'u',delta:'我负责'});
      emit({type:'response.output_audio_transcript.done',item_id:'b',transcript:'缓存失效怎么办？'});
      emit({type:'conversation.item.input_audio_transcription.completed',item_id:'u',transcript:'我负责缓存。'});
    };
  };
  await pc.setRemoteDescription({type:'offer',sdp:body.sdp});
  await pc.setLocalDescription(await pc.createAnswer());
  if(pc.iceGatheringState!=='complete')await new Promise(resolve=>{
    pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==='complete')resolve()};
  });
  return Response.json({sdp:pc.localDescription.sdp});
};
"""


def run(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge",
            headless=True,
            args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
        )
        page = browser.new_page(viewport=dict(width=1360, height=840))
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route(
            "**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort()
        )
        page.add_init_script(PEER)

        def snap(tag):
            if folder := os.getenv("PA_UI_SHOTS"):
                page.screenshot(path=str(Path(folder) / (tag + ".png")))

        for mode in ("电话面试", "视频面试"):
            page.goto(base + "/career")
            page.click("#example")
            page.click("#preview")
            page.click("#approve")
            page.locator(".call-modes").wait_for()
            snap("entry")
            page.get_by_role("button", name=mode).click()
            page.locator("#callStart:enabled").wait_for()
            assert page.evaluate("opened.length===0")
            snap("consent")
            page.click("#callStart")
            try:
                page.get_by_text("我负责缓存。", exact=True).wait_for()
            except Exception:
                print(
                    errors,
                    page.locator("#callError").text_content(),
                    page.locator("#message").text_content(),
                )
                raise
            assert page.inner_text("#callCaptions").index("我负责") < page.inner_text(
                "#callCaptions"
            ).index("缓存失效")
            page.click("#micToggle")
            assert page.evaluate("!opened[0].enabled")
            page.click("#micToggle")
            page.click("#captionToggle")
            assert not page.is_visible("#callCaptions")
            page.click("#captionToggle")
            assert page.evaluate("opened.length===1")
            if mode == "视频面试":
                snap("interviewer")
                page.click("#camToggle")
                page.locator("#selfView").wait_for()
                assert page.evaluate(
                    "opened[1].kind==='video' && peer.getReceivers().every(r=>r.track.kind==='audio')"
                )
                snap("video")
                page.click("#camToggle")
                assert page.evaluate("opened[1].readyState==='ended'")
                page.set_viewport_size(dict(width=390, height=760))
                assert page.evaluate("interviewCall.scrollWidth<=interviewCall.clientWidth")
                snap("narrow")
                page.evaluate("pipe.close()")
            else:
                assert not page.is_visible("#camToggle")
                snap("phone")
                page.evaluate("window.failSave=true")
                page.click("#hangUp")
                page.locator("#retryCall").wait_for()
                assert page.evaluate("opened.every(t=>t.readyState==='ended')")
                page.click("#retryCall")
            page.get_by_text(mode + "复盘", exact=False).first.wait_for()
            assert page.evaluate("opened.every(t=>t.readyState==='ended')")
            assert page.inner_text("#stage").count("我负责缓存。") >= 1
            assert not errors, errors
        browser.close()
        print(
            "PASS loopback WebRTC phone/video, consent, interrupt, delayed captions, local video, mute, hangup, disconnect and review"
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        with subprocess.Popen(
            [
                ROOT / "engine/Scripts/python.exe",
                "-I",
                "-B",
                "-X",
                "utf8",
                ROOT / "tests/career_smoke.py",
                tmp,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                run("http://127.0.0.1:" + str(int(proc.stdout.readline())))
            finally:
                proc.stdin.close()
                proc.wait(timeout=10)
