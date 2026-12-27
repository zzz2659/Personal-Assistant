"""Visible per-account Edge. Work only on an identified, single-job application page."""
import re
import os
from urllib.parse import urlsplit
from collections import Counter
from assistant.adapters.career_edge import profile_dir, edge_path
from assistant.contracts.ports import Failure

LABELS = {
    "姓名": ["姓名", "真实姓名", "中文姓名", "姓名(中文)", "姓名（中文）", "FullName"],
    "手机": ["手机号", "手机", "联系电话", "手机号码", "移动电话", "Phone", "Mobile"],
    "邮箱": ["邮箱", "电子邮箱", "电子邮件", "联系邮箱", "常用邮箱", "Email", "E-mail"],
    "学校": ["学校", "就读学校", "学校名称", "院校名称", "毕业院校"],
    "专业": ["专业", "专业名称", "所学专业"],
    "学历": ["学历", "最高学历", "教育程度"],
    "毕业时间": ["毕业时间", "预计毕业时间", "毕业年月"],
    "每周出勤天数": ["每周出勤天数", "每周实习天数", "每周可实习天数"],
    "实习月数": ["实习月数", "可实习月数", "可实习时长(月)", "可实习时长（个月）"],
    "到岗时间": ["到岗时间", "预计到岗时间", "最快到岗时间"],
    "附件": ["附件简历", "上传简历", "简历附件", "上传附件简历", "上传个人简历", "个人简历", "简历", "Resume", "CV"],
}
NAMES = {n.casefold(): k for k, labels in LABELS.items() for n in labels}
FINAL = re.compile(r"^(确认投递|提交申请|确认提交申请|提交简历|提交投递|确认提交|投递简历|提交职位申请|Submit application)$", re.I)
SUCCESS = re.compile(r"^(?:简历)?(?:投递成功|申请成功|已成功投递|申请已提交|简历提交成功|Application submitted)[！!。]?$", re.I)
INPUTS = "input,select,textarea"

# No password values, cookies, hidden fields, or verification codes are extracted.
DESCRIBE = r"""els=>els.map((e,i)=>{
 const label=(e.labels?.[0]?.innerText||e.getAttribute('aria-label')||e.closest('[class*="form-item"],[class*="formItem"]')?.querySelector('label')?.innerText||e.placeholder||'').trim();
 const type=e.type;
 if(e.disabled||e.readOnly||type==='hidden'||(!e.getClientRects().length && type!=='file'))return null;
 if(type==='password'||/验证码|密码|动态码|短信验证|OTP|captcha/i.test(label)||e.autocomplete==='one-time-code')return {blocked:true};
 const empty=type==='file'?!e.files.length:!e.value;
 return {i,label:label.slice(0,70),type,empty,required:e.required||e.getAttribute('aria-required')==='true',checked:e.checked,
 action:e.form?.getAttribute('action')?e.form.action:'',options:e.tagName==='SELECT'?[...e.options].map(o=>o.text.trim()).slice(0,120):[]}
}).filter(Boolean)"""


class Window:
    def __init__(self):
        self.engine = None
        self.context = None

    async def close(self):
        try:
            if self.context:
                await self.context.close()
        finally:
            self.context = None
            if self.engine:
                await self.engine.stop()
                self.engine = None

    async def start(self, folder, uid, job):
        from playwright.async_api import async_playwright

        path = profile_dir(folder, uid)
        try:
            self.engine = await async_playwright().start()
            self.context = await self.engine.chromium.launch_persistent_context(
                str(path),
                executable_path=str(edge_path()),
                headless=False,
                no_viewport=True,
                accept_downloads=False,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if k.upper()
                    in {
                        "SYSTEMROOT",
                        "WINDIR",
                        "USERPROFILE",
                        "TEMP",
                        "TMP",
                        "PATH",
                        "PROGRAMFILES",
                        "PROGRAMFILES(X86)",
                        "PROGRAMDATA",
                        "LOCALAPPDATA",
                        "APPDATA",
                        "USERNAME",
                        "SYSTEMDRIVE",
                        "COMSPEC",
                    }
                },
                timeout=20000,
            )
            self.page = (
                self.context.pages[0] if self.context.pages else await self.context.new_page()
            )
            self.page.set_default_timeout(4500)
            await self.page.goto(job["url"], wait_until="domcontentloaded", timeout=22000)
        except Exception:
            await self.close()
            raise Failure("applyedge") from None

    async def identify(self, job):
        if not self.context or not self.context.pages:
            raise Failure("applyedge")
        page = self.context.pages[-1]
        site = urlsplit(job["url"])
        where = urlsplit(page.url)
        if (
            where.scheme != "https"
            or where.netloc != site.netloc
            or re.search(r"login|signin|register|passport|auth", where.path, re.I)
        ):
            raise Failure("form")
        title = page.get_by_text(job["title"], exact=True)
        if not await title.count() or not await title.first.is_visible():
            raise Failure("form")
        # Require the target job number in the URL or on-screen alongside the title.
        key = site.query.split("=")[-1] if site.query else site.path.split("/")[-2]
        code = re.search(r"(?:职位\s*ID[：:]\s*|\()(A\d+|J\d+)", job["title"] + job["info"])
        if key not in page.url and (
            not code or not await page.get_by_text(code[1], exact=False).first.is_visible()
        ):
            raise Failure("form")
        if await page.get_by_text(
            re.compile("已投递|已申请|已下线|已截止|岗位已关闭|职位已关闭|已停止招聘")
        ).first.is_visible():
            raise Failure("form")
        return page

    async def inspect(self, job, profile):
        page = await self.identify(job)
        version = await page.evaluate(
            """() => {
          if (!window.__paFormWatch) {
            const state={id:crypto.randomUUID(), changes:0};
            for(const event of ['input','change','reset']) document.addEventListener(event,()=>state.changes++,true);
            window.__paFormWatch=state;
          }
          return [window.__paFormWatch.id,window.__paFormWatch.changes];
        }"""
        )
        fields = await page.locator(INPUTS).evaluate_all(DESCRIBE)
        if not fields or any(
            f.get("blocked")
            or (
                f["action"]
                and not f["action"].startswith("https://" + urlsplit(job["url"]).netloc + "/")
            )
            for f in fields
        ):
            raise Failure("form")
        for f in fields:
            f["key"] = NAMES.get(re.sub(r"[\s*：:]|^请输入|^请选择", "", f["label"]).casefold())
        counts = Counter(f["key"] for f in fields)
        plan = []
        pending = []
        filled = {}
        for f in fields:
            k = f["key"]
            value = profile["filename"] if k == "附件" else profile["fields"].get(k)
            kind = f["type"]
            if (
                value
                and counts[k] == 1
                and (
                    (k == "附件" and kind == "file")
                    or (
                        k != "附件"
                        and kind
                        in ("text", "email", "tel", "number", "month", "textarea", "select-one")
                    )
                )
            ):
                control = page.locator(INPUTS).nth(f["i"])
                if not f["empty"]:
                    filled[k] = await control.evaluate(
                        "e=>e.type==='file'?e.files[0]?.name:e.tagName==='SELECT'?e.selectedOptions[0]?.text:e.value"
                    )
                elif (kind != "select-one" or value in f["options"]) and (
                    kind != "month" or k == "毕业时间"
                ):
                    plan.append(dict(key=k, index=f["i"], label=f["label"], type=kind, value=value))
            if f["required"] and (
                not f["checked"] if kind in ("radio", "checkbox") else f["empty"]
            ):
                pending.append(f["label"] or "未命名必填项")
        if not plan and not filled:
            raise Failure("form")
        button = page.get_by_role("button", name=FINAL)
        ready = bool(
            filled
            and not pending
            and not plan
            and await button.count() == 1
            and await button.is_visible()
            and await button.is_enabled()
        )
        if ready and not await button.evaluate(
            """b=> !b.getAttribute('formaction') &&
            (!b.form || (!b.form.getAttribute('action') || new URL(b.form.action).origin===location.origin))"""
        ):
            ready = False
        return dict(
            plan=plan,
            pending=pending,
            filled=filled,
            ready=ready,
            button=await button.inner_text() if ready else "",
            binding=(page, page.url, fields, version),
        )

    async def fill(self, job, profile, snapshot, pdf):
        expected = snapshot["binding"]
        for item in sorted(snapshot["plan"], key=lambda v: v["key"] == "附件"):
            page = await self.identify(job)
            if page != expected[0] or page.url != expected[1]:
                raise Failure("changedform")
            fresh = await self.inspect(job, profile)
            if item not in fresh["plan"]:
                raise Failure("changedform")
            node = page.locator(INPUTS).nth(item["index"])
            if item["key"] == "附件":
                await node.set_input_files(
                    dict(name=profile["filename"], mimeType="application/pdf", buffer=pdf)
                )
            elif item["type"] == "select-one":
                await node.select_option(label=item["value"])
            else:
                await node.fill(item["value"])

    async def submit(self, job, snapshot):
        page = await self.identify(job)
        if page != snapshot["binding"][0] or page.url != snapshot["binding"][1]:
            raise Failure("changedform")
        if await page.get_by_text(SUCCESS).first.is_visible():
            raise Failure("changedform")
        button = page.get_by_role("button", name=FINAL)
        await button.click(timeout=4000)
        try:
            await page.get_by_text(SUCCESS).first.wait_for(timeout=7500)
            return urlsplit(page.url).netloc == urlsplit(job["url"]).netloc
        except Exception:
            return False
