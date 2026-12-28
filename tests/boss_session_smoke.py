"""Exercise ordinary Edge with a temporary profile and a loopback-only site."""
import asyncio
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assistant.adapters import boss_reader as reader, boss
from assistant.contracts.ports import Failure

USER = "Example User"
JOB = dict(
    id="role001", title="Java Intern", company="Example Co", detail="Example", recruiter="Recruiter"
)
ACCOUNT = dict(id="e" * 32)


class Handler(BaseHTTPRequestHandler):
    continuing = False

    def log_message(self, *args):
        pass

    def do_GET(self):
        html = """<!DOCTYPE html><meta charset="utf-8"><ul id="account"><li><a href="/web/user/">登录</a></li></ul>
        <script>
        function login(){
            localStorage.setItem('sample','yes');
            document.querySelector('#account').innerHTML='<li class="nav-figure">Example User</li>';
        }
        if(localStorage.getItem('sample'))login();else setTimeout(login,8500);
        </script>"""
        if self.path.startswith("/security"):
            html = """<!DOCTYPE html><p>Verification</p><script>
            setTimeout(()=>location.replace('/security?step='+Date.now()),1200)
            </script>"""
        elif self.path.startswith("/web/geek/jobs"):
            html += """<ul><li class="job-card-box"><a href="https://www.zhipin.com/job_detail/role001.html">Java Intern</a><br>
            <a href="https://www.zhipin.com/gongsi/example">Example Co</a><br>Example City</li></ul>"""
        elif self.path.startswith("/job_detail/"):
            label = "继续沟通" if self.continuing else "立即沟通"
            html += f"""<ul><li class="job-title">Java Intern</li><li class="company-name">Example Co</li>
            <li class="job-boss-name">Recruiter</li></ul><button onclick="location.href='/web/geek/chat'">{label}</button>"""
        elif self.path.startswith("/web/geek/chat"):
            html += """<ul id='log'><li class='chat-position'>Example Co<br>Java Intern<br>Recruiter</li></ul>
              <input id='chat-input' class='chat-input'><button onclick="
              const sent=document.createElement('li');sent.className='message-item item-myself';
              sent.innerText=document.querySelector('input').value;document.querySelector('#log').append(sent)">发送</button>"""
            if self.continuing:
                html += """<ul><li class='message-item item-friend'>Hello?</li><li class='resume-current'>sample.pdf</li></ul>
                <button onclick="this.outerHTML='<p>简历发送成功</p>'">发送简历</button>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(html.encode())


async def blocked(action, code="boss_target"):
    try:
        await action
    except Failure as exc:
        assert exc.code == code, exc.code
    else:
        raise AssertionError("Expected refusal")


async def check(folder, port):
    base = f"http://127.0.0.1:{port}"
    helper = folder / "fixture.ps1"
    ps = reader.HELPER.read_text(encoding="utf-8-sig")
    start = ps.index("    if ($address.Scheme")
    end = ps.index(" {", start)
    guard = f"    if ($address.Scheme -eq 'http' -and $address.Host -eq '127.0.0.1' -and $address.Port -eq {port})"
    helper.write_text(
        (ps[:start] + guard + ps[end:]).replace("-lt 200)", "-lt 30)"), encoding="utf-8-sig"
    )
    shutil.copy(reader.HELPER.with_name("boss-contact.ps1"), folder)
    reader.HELPER = helper
    reader.JOBS = base + "/web/geek/jobs"
    boss.SITE = base
    reader.HOME = base + "/"
    events = []
    edge = boss.BossEdge(folder)
    session = edge.session

    def progress(stage, *args):
        events.append(stage)

    try:
        user, rows, partial = await edge.read(
            ACCOUNT, dict(terms="Java"), "", interactive=True, progress=progress
        )
        assert (
            user == USER
            and len(rows) == 1
            and not partial
            and events == ["reading", "waiting", "resumed"]
        ), events
        await edge.close()
        pid = session.browser.pid
        await edge.show(ACCOUNT, None)
        manual = session.manual[reader.HOME]
        await edge.show(ACCOUNT, None)
        assert manual is session.manual[reader.HOME]
        assert await edge.login(ACCOUNT, USER, progress) == USER
        assert (
            session.browser.pid == pid and not manual.is_closed() and events.count("waiting") == 1
        )
        print("PASS login, resume, read, manual reuse and shared identity", flush=True)
        await edge.shutdown()
        try:
            await session.ensure(ACCOUNT)
            assert session.browser.pid == pid and not manual.is_closed()
        finally:
            await manual.close()
        assert (await edge.inspect(ACCOUNT, JOB, USER))[0] == JOB["recruiter"]
        await blocked(edge.deliver(ACCOUNT, dict(JOB, recruiter="Other"), USER, "hello", "Blocked"))
        await edge.deliver(ACCOUNT, JOB, USER, "hello", "Sample")
        print("PASS recipient and simulated greeting", flush=True)
        Handler.continuing = True
        await blocked(edge.inspect(ACCOUNT, JOB, USER), "boss_contacted")
        await blocked(edge.deliver(ACCOUNT, JOB, USER, "hello", "Duplicate"))
        assert await edge.latest(ACCOUNT, JOB, USER) == "Hello?"
        await blocked(edge.deliver(ACCOUNT, dict(JOB, incoming="Old"), USER, "reply", "Blocked"))
        await edge.deliver(ACCOUNT, dict(JOB, incoming="Hello?"), USER, "reply", "Yes")
        await blocked(edge.deliver(ACCOUNT, JOB, USER, "resume", "other.pdf"))
        await edge.deliver(ACCOUNT, JOB, USER, "resume", "sample.pdf")
        print("PASS duplicate, simulated reply and resume")
        await blocked(
            reader.snapshot(session, ACCOUNT, base + "/security", "scan", progress),
            "boss_verification",
        )
        assert events[-1] == "waiting"
        print("PASS stop on repeated verification")
    finally:
        for window in session.manual.values():
            await window.close()
        await edge.shutdown()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory(
        ignore_cleanup_errors=True
    ) as tmp:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            asyncio.run(check(Path(tmp), server.server_port))
        finally:
            server.shutdown()
