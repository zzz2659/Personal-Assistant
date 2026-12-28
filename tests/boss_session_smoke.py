"""Run explicitly on Windows. Temporary visible Edge, intercepted traffic and fictional data."""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assistant.adapters.boss import BossEdge


async def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        e = BossEdge(Path(d))
        a = {"id": "e" * 32}
        stages = []

        async def serve(route):
            html = """<html><body><ul id='account'><li><a href='/web/user/'>登录</a></li></ul>
   <ul><li class='job-card-box'><a href='https://www.zhipin.com/job_detail/role001.html'>Java 实习</a><br>
   <a href='https://www.zhipin.com/gongsi/example'>Example Co</a><br>Example City</li></ul>
   <script>
   const delay=localStorage.getItem('fixture') ? 200 : 8000;
   setTimeout(()=>{
     localStorage.setItem('fixture', 'ready');
     document.getElementById('account').innerHTML="<li class='nav-figure'>Example User</li>";
   }, delay)
   </script></body></html>"""
            await route.fulfill(status=200, body=html, content_type="text/html; charset=utf-8")

        try:
            s = e.session
            await s.ensure(a)
            await s.window.context.route("**/*", serve)
            before = s.pid
            report = lambda *args: stages.append(args[0])
            who = await e.login(a, "", report)
            await e.close()
            assert s.pid == before and len(s.window.context.pages) == 1
            await e.show(a, {"id": "role001"})
            detail = s.window.context.pages[-1]
            await detail.wait_for_load_state("domcontentloaded")
            assert await detail.evaluate("localStorage.getItem('fixture')") == "ready"
            user, rows, partial = await e.read(
                a, {"terms": "Java、AI"}, who, interactive=True, progress=report
            )
            await e.close()
            assert stages.count("waiting") == 1 and stages.count("resumed") == 1
            assert (
                not detail.is_closed()
                and user == "Example User"
                and len(rows) == 1
                and not partial
                and len(s.window.context.pages) == 2
                and s.pid == before
            )
        finally:
            await e.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
    print("PASS Edge session reuse, verification, independent detail and two searches")
