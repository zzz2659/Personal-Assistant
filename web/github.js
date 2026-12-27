'use strict';
(()=>{
 const panel=$('ghPanel'),info=$('ghInfo'),list=$('ghFiles');
 let current=null,busy=false;
 const errors={
  remote:'无法读取 GitHub 最新版本。请检查网络后重试，未生成更新包。',
  local:'本机同步脚本运行失败，请检查目录权限和安装环境。',
  git:'无法读取本地 Git 项目，请检查 Git 和工作目录。',
  unconfigured:'此项目尚未设置发布基准，请在 Codex 中运行 $github-safe-sync 初始化。',
  profile:'同步配置与此项目不匹配，请在 Codex 核对。',
  stale:'本地或远端版本已改变，请重新检查后再打包。',
  blocked:'存在未解决的风险，或没有可打包的变动。',
  tampered:'更新包文件与原清单不匹配，请重新检查并生成。',
  no_package:'尚未生成更新包。请先检查差异。',
  busy:'另一个窗口正在检查，请稍后重试。'
 };
 const labels={add:'新增',update:'修改',delete:'仅提示删除',remote:'远端已变',conflict:'冲突',curated:'需单独脱敏'};
 function row(kind,text,warn=false){
  const item=document.createElement('div'),tag=document.createElement('span');
  tag.textContent=kind;if(warn)item.className='warning';item.append(tag,document.createTextNode(text));list.append(item)
 }
 async function run(operation){
  if(busy)return;
  const input={operation};
  if(operation==='prepare')input.ticket=current.ticket;
  current=null;busy=true;list.replaceChildren();info.classList.remove('error');
  $('ghPackage').hidden=$('ghCopy').hidden=true;$('ghPrepare').hidden=false;
  $('ghCheck').disabled=$('ghVerify').disabled=$('ghPrepare').disabled=true;
  info.textContent=operation==='prepare'?'正在复核版本并生成本机更新包…':operation==='check'?'正在比较本机与公开版本…':'正在匿名读取 GitHub 的 main 分支…';
  try{
   const {result:r}=await request('v1/invoke',{action:'github.sync',input});
   if(r.error)throw Error(errors[r.error]||errors.local);
   current=r;
   $('ghTarget').textContent=r.repo+'  /  main  ·  '+r.head.slice(0,8)+(Number.isInteger(r.cacheSeconds)?'  ·  远端快照 '+r.cacheSeconds+' 秒前，打包时联网复核':'');
   if(operation==='verify'){
    info.textContent=r.verified?'已核验 '+r.count+' 个文件，内容全部一致。':'还有 '+r.remaining.length+' 个文件未发布或内容不同。';
    for(const p of r.remaining)row('未匹配',p,true);
    return
   }
   for(const b of r.blocked)row('阻止',b.path+' · '+b.reason,true);
   for(const c of r.changes)if(!r.blocked.some(b=>b.path===c.path))row(labels[c.kind],c.path,!['add','update'].includes(c.kind));
   const skipped=r.changes.filter(c=>!['add','update'].includes(c.kind)).length;
   info.textContent=(operation==='prepare'?'已生成 '+r.count+' 个文件，尚未上传。':
     r.blocked.length||r.changes.some(c=>c.kind==='conflict')?'存在风险或冲突，暂不能生成更新包。':
     r.ready?'可打包 '+r.ready+' 个文件。':'没有可自动发布的改动。')+
     (skipped?'有 '+skipped+' 项需单独处理。':'')+
     '已排除 '+r.excluded+' 项。'+(r.untracked?'另有 '+r.untracked+' 个未纳入 Git 的候选文件，未打包。':'');
   if(operation==='prepare'){
    $('ghPath').value=r.package;$('ghPackage').hidden=$('ghCopy').hidden=false;$('ghPrepare').hidden=true;
   }else $('ghPrepare').disabled=!r.canPrepare
  }catch(e){info.textContent=e.message;info.classList.add('error');$('ghTarget').textContent='GitHub · 同步检查未完成'}
  finally{busy=false;$('ghCheck').disabled=$('ghVerify').disabled=false}
 }
 function open(op){
  closeMenus();$('side').classList.remove('open');
  if(!panel.open)panel.showModal();run(op)
 }
 $('ghOpen').onclick=()=>open('check');
 $('ghCheck').onclick=()=>run('check');
 $('ghVerify').onclick=()=>run('verify');
 $('ghPrepare').onclick=()=>run('prepare');
 $('ghCopy').onclick=async()=>{
  if(!current?.package)return;
  const instruction='$github-safe-sync 请核对 '+current.repo+' 的 main 分支，更新包编号 '+current.package.split(/[\\/]/).pop()+
    '，基于 '+current.head+'。先检查待发布清单、测试和内容，展示差异并等我确认。确认后用 Skill 的 Git 发布命令一次提交审核通过的更新包，保留独立历史，不删除远端文件。若需登录，由我在本机完成。发布后回读核验。';
  try{await navigator.clipboard.writeText(instruction);$('ghCopy').textContent='已复制';setTimeout(()=>$('ghCopy').textContent='复制发布指令',2300)}
  catch{$('ghPath').value=instruction;$('ghPath').select();info.textContent='请按 Ctrl+C 复制已选中的指令。'}
 };
 window.routeGitHub=text=>{
  if(!/^\/github(?:\s|$)/i.test(text)||/^\/github\s+咨询\s+\S/i.test(text))return false;
  open(/^\/github\s+(核验|验证|verify)$/i.test(text)?'verify':'check');return true
 }
})();
