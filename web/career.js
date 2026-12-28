'use strict';
const $ = (id) => document.getElementById(id);
const paths = {
  panel: 'M5 3.5h14Q21.5 3.5 21.5 6v12q0 2.5-2.5 2.5H5Q2.5 20.5 2.5 18V6Q2.5 3.5 5 3.5ZM9 4v16',
  folder: 'M3 7V5a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v12H3ZM3 10h18',
  send: 'M3 10 21 3l-7 18-3-8-8-3ZM11 13 21 3',
  person: 'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M4 21v-2q0-4 8-4t8 4v2',
  glass: 'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0M16 16l6 6',
  bubble: 'M4 4h16q2 0 2 2v10q0 2-2 2H9l-6 4V6q0-2 1-2ZM8 9h9M8 13h5',
  back: 'M20 12H4m7-7-7 7 7 7',
  next: 'M4 12h16m-7-7 7 7-7 7',
  plus: 'M12 4v16M4 12h16',
  case: 'M4 7h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V9q0-2 2-2Zm4 0V5q0-2 2-2h4q2 0 2 2v2M2 12q10 4 20 0M12 13v3',
  doc: 'M5 3h10l4 4v14H5ZM14 3v5h5M8 12h8m-8 4h6',
  shield: 'M12 2 3 6v5q0 7 9 11 9-4 9-11V6ZM8 12l3 3 5-6',
  upload: 'M4 15v5h16v-5M12 3v13m-5-8 5-5 5 5',
  refresh: 'M21 10a9 9 0 1 0-2 8M21 4v6h-6',
  spark: 'M9 5q1 8 7 8-6 1-7 8-1-7-7-8 6 0 7-8ZM18 2v7m-3-4h6',
};
for (const e of document.querySelectorAll('[data-icon]')) {
  const ns = 'http://www.w3.org/2000/svg',
    svg = document.createElementNS(ns, 'svg'),
    p = document.createElementNS(ns, 'path');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  p.setAttribute('d', paths[e.dataset.icon]);
  svg.append(p);
  e.replaceWith(svg);
}
const systemTheme = matchMedia('(prefers-color-scheme: dark)');
function applyTheme() {
  const mode = localStorage.getItem('pa.theme') || 'system';
  document.documentElement.toggleAttribute('data-dark', mode === 'dark' || (mode === 'system' && systemTheme.matches));
}
applyTheme();
systemTheme.onchange = applyTheme;
window.addEventListener('storage', (event) => {
  if (event.key === 'pa.theme' || !event.key) applyTheme();
});

const narrow = matchMedia('(max-width: 890px)');
function sidebar(open) {
  $('side').hidden = !open;
  $('menu').hidden = open;
  $('veil').hidden = !open || !narrow.matches;
  document.querySelector('main').inert = !$('veil').hidden;
  document.body.classList.toggle('collapsed', !open);
}
function layout() {
  sidebar(!narrow.matches && localStorage.getItem('pa.collapsed') !== '1');
}
function toggleSidebar(open) {
  if (!narrow.matches) localStorage.setItem('pa.collapsed', open ? '0' : '1');
  sidebar(open);
  $(open ? 'hide' : 'menu').focus();
}
$('menu').onclick = () => toggleSidebar(true);
$('hide').onclick = $('veil').onclick = () => toggleSidebar(false);
narrow.onchange = layout;
layout();
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('veil').hidden && !$('confirm').open) toggleSidebar(false);
});

const phase = { ready: '待开始', active: '进行中', paused: '已暂停', done: '已结束' };
const errors = {
  boss_login: '官网要求登录或验证。点「核验登录」完成验证，原有推荐会保留。',
  boss_verification: 'BOSS 官网反复要求验证，助手已停止本次操作。请稍后在「账号与登录」进入官网核对，原有推荐已保留。',
  boss_cancelled: '登录或筛选窗口已关闭，本次操作已停止。可重新点击「立即筛选」。',
  boss_account: '官网显示的账号与上次核验不一致。请在「账号与登录」打开官网核对，未替换原账号。',
  boss_page: '无法核实 BOSS 页面或操作结果。已停止，请到官网核实后再继续。',
  boss_partial: '部分方向未能读取，已保留本次筛到的岗位。可稍后重新筛选。',
  expired: '确认信息已过期，请重新核对接收人和内容。',
  boss_target: '无法唯一核对岗位、招聘者或消息状态。请检查是否勾选同一招聘者，涉及发送请先在官网核实。',
  joburl: '目前支持商汤、字节和联影的官方岗位详情链接，请去掉跟踪参数。',
  jobpage: '详情无法核实、已过期或有条件不符，请刷新岗位并核对官网。',
  applyedge: '请先关闭该账号已打开的独立 Edge 窗口，再重试本次操作。',
  form: '尚未识别到属于该岗位的可填写表单。请完成登录、进入对应申请表，核对岗位名称和编号。无法识别的表单请在官网手动处理。',
  changedform: '页面发生变化，已停止。请检查官网已填写的部分，重新预览。',
  sent: '此岗位已尝试提交，请在官网核实投递记录，避免重复申请。',
  incomplete: '请先核对姓名、手机、邮箱和毕业年月。',
  applyerror: '操作中断，请检查官网和表单。若已确认提交，请先核实投递结果。',
  edge: '无法启动独立窗口。请检查 Edge 安装、目录权限和 UserDataDir 策略。',
  linked: '官网已绑定账号。请先在原窗口退出，再解除绑定后修改官网。',
  portal: '请填写公开的 HTTPS 招聘入口，不含查询参数、账号信息或登录令牌。预设平台请使用原始官网地址。',
  query: '搜索只接受公开的公司、岗位和城市关键词，请移除私人信息与特殊符号。',
  vault: '本机加密记录无法读写，请核对当前 Windows 账号及文件权限。',
  identifier: '账号标识仅支持手机号或邮箱，也可以留空。',
  duplicate: '已存在相同记录，请直接编辑原记录。',
  search: '搜索服务暂不可用。可以打开官网，手动加入已核实的资料。',
  large: '请缩短材料。岗位最多 6000 字，简历最多 12000 字，文件最大 5 MB。',
  document: '无法提取文字。请使用未加密的文字版 PDF（最多 12 页）、DOCX、UTF-8 文本，或直接粘贴。',
  conflict: '记录已改变，请重新打开列表或加载最新场次。',
  busy: '当前有任务正在执行，请稍后再试。',
  missing: '找不到该场次。',
  write: '文件写入失败，原答已保留，可重新导出。',
  invalid: '请检查材料是否为空或超出长度限制。',
  forbidden: '未通过确认，请重新预览。',
  coach: '模型未返回符合要求的内容。已保留原记录，可重试。',
  unsupported: '所选模型不可用，请刷新并更换。',
};
let lib,
  current,
  chosen = '',
  busy = false;
const drafts = new Map();
const el = (tag, text = '', cls = '') => {
  const n = document.createElement(tag);
  if (text) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
function box(cls, ...children) {
  const n = el('div', '', cls);
  n.append(...children);
  return n;
}
function btn(text, fn, cls = '') {
  const n = el('button', text, cls);
  n.type = 'button';
  n.onclick = () => run(fn);
  return n;
}
function tell(text = '', ok = false) {
  $('message').hidden = !text;
  $('message').textContent = text;
  $('message').className = ok ? 'good' : '';
  if (text) $('message').scrollIntoView({ block: 'nearest' });
}
async function run(fn) {
  if (busy) return;
  busy = true;
  tell();
  const main = document.querySelector('main');
  main.setAttribute('aria-busy', 'true');
  const controls = [
    ...document.querySelectorAll('#practice :is(button, textarea, input, select), aside button:not(#hide)'),
  ].filter((x) => !x.disabled);
  controls.forEach((x) => (x.disabled = true));
  try {
    await fn();
  } catch (e) {
    tell(e.message || '操作未完成，请重试。');
  } finally {
    busy = false;
    controls.forEach((x) => (x.disabled = false));
    main.removeAttribute('aria-busy');
  }
}
async function api(action, input = {}) {
  const file = ['import', 'resume', 'voice'].includes(action);
  let r;
  try {
    r = await fetch(file ? '/v1/career/' + action : '/v1/invoke', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(file ? input : { action: 'career.' + action, input }),
    });
  } catch {
    throw Error('连接中断，请重新打开场次核对进度。');
  }
  const result = await r.json().catch(() => ({}));
  if (!r.ok)
    throw Error(
      errors[result.error] ||
        '请求未完成（' + (result.error || r.status) + '）。请检查模型或服务状态，原记录仍保留。',
    );
  return result;
}
function confirmView(title, tip, content, action) {
  const d = $('confirm');
  $('dialogTitle').textContent = title;
  $('dialogTip').textContent = tip;
  $('content').replaceChildren(content);
  $('approve').textContent = action;
  return new Promise((resolve) => {
    d.returnValue = '';
    d.onclose = () => resolve(d.returnValue === 'yes');
    d.showModal();
  });
}
function steps(i) {
  document
    .querySelectorAll('#steps li')
    .forEach((n, k) => (n.className = k === i ? 'active' : k < i ? 'complete' : ''));
}
function counts() {
  for (const k of ['resume', 'job'])
    $(k + 'Count').textContent = $(k).value.length + ' / ' + $(k).maxLength;
}
function selectJob() {
  const v = lib.materials.find((x) => x.id === Number($('jobs').value));
  $('job').value = v?.text || '';
  $('title').value = v?.name || '';
  counts();
}
$('jobs').onchange = selectJob;
$('job').oninput = $('resume').oninput = counts;
$('useProfile').onclick = () => run(async () => {
  const {result} = await api('profile', {op:'list'});
  if (!result.summary) throw Error('请先在求职资料库填写经历或技能。');
  if (result.summary.length > $('resume').maxLength) throw Error('档案超过 12000 字，请复制相关经历到本次练习。');
  if ($('resume').value && !(await confirmView('替换本次练习的简历？', '已保存的档案和历史练习不受影响。',
    el('p', '使用当前求职档案，不含基本信息和 PDF。'), '确认使用'))) return;
  $('label').value = '求职档案';
  $('resume').value = result.summary;
  counts();
});
function navigation() {
  $('history').replaceChildren();
  if (!lib.sessions.length) $('history').append(el('p', '完成岗位匹配后，练习会显示在这里。'));
  for (const s of lib.sessions) {
    const b = btn('', () => openSession(s.id), current?.id === s.id ? 'active' : '');
    b.append(
      el('span', s.title),
      el('small', '#' + s.id + ' · ' + phase[s.phase]),
    );
    b.title = s.label + ' · ' + s.updated + ' UTC';
    $('history').append(b);
  }
}
async function library() {
  lib = await api('library');
  if (!lib.models.includes(chosen))
    chosen = lib.models.includes(lib.default) ? lib.default : lib.models[0];
  const sel = $('jobs'), old = sel.value;
  sel.replaceChildren(new Option('新岗位', ''));
  for (const m of lib.materials.filter(x => x.kind === 'job'))
    sel.add(new Option('V' + m.id + ' · ' + m.name, m.id));
  sel.value = old;
  navigation();
}
let opening = null;
function reset(copy) {
  window.endInterviewVoice?.();
  opening = null;
  current = null;
  steps(0);
  $('setup').hidden = false;
  $('stage').hidden = true;
  $('materials').reset();
  if (copy) {
    if (copy.data.job_id)
      opening = { job_id: copy.data.job_id, text: copy.job.text, title: copy.job.name };
    $('jobs').value = copy.job.id;
    selectJob();
    $('resume').value = copy.resume.text;
    $('label').value = copy.resume.name;
    for (const k of ['mode', 'round', 'minutes']) $(k).value = copy.data[k] === 5 ? 15 : copy.data[k];
  }
  history.replaceState(null, '', location.pathname);
  counts();
  navigation();
  window.scrollTo(0, 0);
}
$('new').onclick = () => run(() => reset());
$('refresh').onclick = () =>
  run(async () => {
    await library();
    if (current) await openSession(current.id);
  });
$('example').onclick = () =>
  run(async () => {
    if (
      ($('job').value || $('resume').value) &&
      !(await confirmView(
        '替换当前输入？',
        '已保存的档案和练习不受影响。',
        el('p', '未保存的输入将替换成虚构示例。'),
        '使用示例',
      ))
    )
      return;
    $('jobs').value = '';
    $('title').value = '示例书店 · Java 后端实习生';
    $('label').value = '练习示例';
    $('job').value =
      '熟悉 Java、MySQL 和 Redis。\n负责订单与库存服务的开发。\n每周到岗 4 天，至少实习 3 个月。\n在校生，有生产环境经验优先。';
    $('resume').value =
      '计算机专业硕士在读，近期可到岗，可实习 4 个月。\n我负责 Java 书店项目的库存扣减，用 MySQL 条件更新避免超卖，通过了模拟测试。';
    counts();
  });
$('upload').onclick = () => $('file').click();
$('file').onchange = () =>
  run(async () => {
    const file = $('file').files[0];
    $('file').value = '';
    if (!file) return;
    if (file.size > 5242880) throw Error(errors.large);
    const data = await new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(r.result.split(',')[1]);
      r.onerror = () => reject(Error(errors.document));
      r.readAsDataURL(file);
    });
    const { text } = await api('import', { format: file.name.split('.').pop().toLowerCase(), data });
    $('resume').value = text;
    $('label').value = '本次导入';
    counts();
    tell('已提取简历文字，请检查顺序和隐私信息。', true);
  });
$('materials').onsubmit = (e) => {
  e.preventDefault();
  run(async () => {
    const values = await api(
      'sanitize',
      Object.fromEntries(['title', 'label', 'job', 'resume'].map((k) => [k, $(k).value])),
    );
    const preview = box('columns'),
      fields = {};
    for (const [name, text, caption] of [
      ['title', 'job', '目标岗位'],
      ['label', 'resume', '简历资料'],
    ]) {
      const a = (fields[name] = el('input')),
        b = (fields[text] = el('textarea'));
      for (const [node, key] of [
        [a, name],
        [b, text],
      ]) {
        node.value = values[key];
        node.maxLength = $(key).maxLength;
        node.required = true;
        node.setAttribute('aria-label', '复核' + key);
      }
      if (name === 'label') a.type = 'hidden';
      preview.append(box('', el('b', caption), a, b));
    }
    if (
      !(await confirmView(
        '确认保存的内容',
        '已尝试遮盖常见联系方式。请手动检查姓名、学校、链接和保密信息。可直接编辑下方文字，确认后保存至本机。',
        preview,
        '保存并匹配',
      ))
    )
      return;
    for (const [k, node] of Object.entries(fields)) $(k).value = node.value;
    counts();
    const { session } = await api('match', {
      ...(opening && opening.title === $('title').value && opening.text === $('job').value
        ? { job_id: opening.job_id }
        : {}),
      job: { name: $('title').value, text: $('job').value },
      resume: { name: $('label').value, text: $('resume').value },
      round: $('round').value,
      mode: $('mode').value,
      minutes: Number($('minutes').value),
      confirmed: true,
    });
    await show(session);
  });
};
const version = () => ({ id: current.id, rev: current.rev });
function details(title, ...children) {
  const n = el('details');
  n.append(el('summary', title), ...children);
  return n;
}
function evidence(d) {
  const list = box('');
  for (const e of d.items) {
    const style = { 不符合: 'bad', 有线索: 'info', 符合: 'ok' }[e.status] || '';
    list.append(
      box(
        'evidence',
        box('', el('span', e.status, 'flag ' + style), el('small', e.group + ' · ' + e.label)),
        box('', el('small', '岗位原文'), el('p', e.source)),
        box('', el('p', e.proof || '简历未提供直接证据'), el('small', e.tip)),
      ),
    );
  }
  return list;
}
function picker() {
  const select = el('select');
  select.title = '按次确认后才会发送材料';
  select.setAttribute('aria-label', '面试模型');
  for (const m of lib.models) select.add(new Option(m, m));
  select.value = chosen;
  select.onchange = () => (chosen = select.value);
  return select;
}
async function coach(task, index) {
  const input = { ...version(), task, index, model: chosen };
  const p = await api('preview', input);
  if (
    !(await confirmView(
      task === 'ask' ? '让模型重新出题' : '获取模型点评',
      '以下材料将发送至 ' + chosen + '，可能消耗模型额度。确认前请检查隐私信息。',
      el('pre', p.text),
      '确认发送',
    ))
  )
    return;
  tell('正在等待 ' + chosen + ' 回复…', true);
  const { session } = await api('coach', { ...input, ticket: p.ticket, consent: true });
  tell();
  await show(session, false);
  if (task === 'review')
    $('stage').querySelectorAll('article')[index]?.scrollIntoView({ block: 'start' });
}
async function step(op, extra = {}) {
  const { session } = await api('step', { ...version(), op, ...extra });
  await show(session);
}
function feedback(t) {
  return box(
    'panel',
    el('h3', '本机分析 · 仅检查表达结构'),
    el('p', t.feedback.evidence),
    el('h3', '优先改进'),
    el('p', t.feedback.action),
    el('h3', '参考表达'),
    el('p', t.feedback.reference),
    el('h3', '通过标准'),
    el('p', t.feedback.standard),
  );
}
function review(t, i) {
  const n = el('article');
  n.append(
    el('small', 'Q' + (i + 1) + ' · ' + t.label + ' · ' + t.author),
    el('h3', t.text || '未覆盖'),
  );
  if (!t.answer) {
    n.append(el('p', t.text ? '未作答' : '本题没有触发'));
    return n;
  }
  n.append(el('div', t.answer, 'answer'), details('查看题目依据', el('p', t.source)), feedback(t));
  if (t.comment) n.append(el('h3', t.reviewer + ' · 点评（需核实）'), el('p', t.comment));
  n.append(
    el('h3', '变式题'),
    el('p', t.variant),
    box(
      'actions',
      btn(t.comment ? '重新点评' : '模型点评', () => coach('review', i)),
      btn('复测此题', () => step('retest', { index: i }), 'solid'),
    ),
  );
  return n;
}
async function openSession(id) {
  const { session } = await api('session', { id });
  await show(session);
}
async function show(s, top = true) {
  window.endInterviewVoice?.();
  current = s;
  history.replaceState(null, '', '#' + s.id);
  $('setup').hidden = true;
  const stage = $('stage'),
    d = s.data,
    done = d.phase === 'done',
    ready = d.phase === 'ready',
    paused = d.phase === 'paused';
  stage.hidden = false;
  stage.replaceChildren();
  steps(ready ? 1 : done ? 3 : 2);
  const num = d.turns.filter((t) => t.answer).length;
  stage.append(
    box(
      'row hero',
      box(
        '',
        el('h1', s.job.name),
        ...(d.job_id ? [el('small', d.company + ' · ' + d.job_id)] : []),
        el(
          'p',
          '#' +
            s.id +
            ' · 岗位 V' +
            s.job.id +
            ' · ' +
            s.resume.name +
            ' · ' +
            d.round +
            ' · ' +
            d.minutes +
            ' 分钟',
        ),
      ),
      ready ? btn('换一版材料', () => reset(s)) : el('span', phase[d.phase], 'flag ok'),
    ),
  );
  if (ready) {
    const pending = d.items.filter((x) => ['待确认', '不符合'].includes(x.status)).length;
    stage.append(
      box(
        'panel',
        el('h2', '面试计划 · 3 道主问题 + 1 次追问'),
        el(
          'p',
          '电脑朗读，麦克风作答。可选连续对话，默认校对后提交。项目经历 → 针对首答追问 → 方案取舍 → 岗位验证。按岗位与简历自拟，未检索公司真题。',
        ),
      ),
      box(
        'row',
        box(
          '',
          el('h2', '岗位匹配 · ' + pending + ' 项需核对'),
          el('p', '技能词仅作线索，未覆盖的要求请对照原文确认。'),
        ),
        btn('开始模拟面试', () => step('start'), 'solid'),
      ),
      evidence(d),
    );
  } else {
    if (d.parent)
      stage.append(
        details(
          '复测来源 · 场次 #' + d.parent.id + ' 第 ' + (d.parent.index + 1) + ' 题',
          el('p', d.parent.answer),
          el('p', d.parent.action),
          btn('查看原场次', () => openSession(d.parent.id)),
        ),
      );
    if (done) {
      stage.append(
        box(
          'row hero',
          el('h2', '面试复盘 · 已答 ' + num + ' / ' + d.turns.length),
          box(
            'row',
            picker(),
            btn(
              '导出 Markdown',
              async () => {
                const { path } = await api('export', version());
                tell('已保存到 ' + path, true);
              },
              'solid',
            ),
          ),
        ),
      );
      d.turns.forEach((t, i) => stage.append(review(t, i)));
    } else if (paused) {
      window.stopVoiceAutomation();
      stage.append(
        box('panel', el('h2', '已暂停 · 已答 ' + num + ' 题'), el('p', '已提交的回答保存在本机。')),
        btn('继续面试', () => step('resume'), 'solid'),
      );
    } else {
      const t = d.turns[num],
        key = s.id + '/' + num,
        answer = el('textarea');
      answer.id = 'answer';
      answer.maxLength = 4000;
      answer.placeholder = '语音转写会显示在这里，可校对或手动补充…';
      answer.setAttribute('aria-label', '回答转写');
      answer.value = drafts.get(key) || '';
      answer.oninput = () => drafts.set(key, answer.value);
      const card = el('article');
      const voice = window.interviewVoice(answer, { ...version(), index: num });
      card.append(
        box(
          'row',
          el('span', '第 ' + (num + 1) + ' / ' + (d.parent ? 1 : 4) + ' 题 · ' + t.label, 'flag ok'),
          el('small', t.author),
        ),
        el('h2', t.text, 'question'),
        details('题目依据', el('p', t.source)),
        voice.panel,
        answer,
        box(
          'row',
          box(
            'row',
            picker(),
            btn('模型重新出题', () => {
              window.pauseInterviewVoice?.();
              return coach('ask', num);
            }),
          ),
          box(
            'row',
            btn('暂停', () => step('pause')),
            btn(
              '提交回答',
              async () => {
                if (voice.busy()) throw Error('请先结束录音并等待转写。');
                if (!answer.value.trim()) throw Error('请先录音回答。');
                await step('answer', { index: num, answer: answer.value, spoken: voice.spoken() });
                drafts.delete(key);
              },
              'solid',
            ),
          ),
        ),
      );
      card.querySelector('button.solid:not(.speech-panel button)').dataset.submitAnswer = 'true';
      const pauseButton = Array.from(card.querySelectorAll('button')).find(
        (x) => x.textContent === '暂停',
      );
      if (pauseButton) pauseButton.dataset.pauseAnswer = 'true';
      stage.append(card);
      voice.start();
      if (num && d.mode === 'practice') stage.append(feedback(d.turns[num - 1]));
      stage.append(
        box(
          'actions',
          btn('提前结束', async () => {
            window.pauseInterviewVoice?.();
            if (
              await confirmView(
                '结束这场练习？',
                '只记录已提交的回答。未提交的输入不会写入报告。',
                el('p', '已答 ' + num + ' 题'),
                '结束并复盘',
              )
            )
              await step('finish');
          }),
        ),
      );
    }
    if (!done && num)
      stage.append(
        details(
          '已提交的回答',
          ...d.turns.slice(0, num).map((t) => box('', el('h3', t.text), el('p', t.answer))),
        ),
      );
    stage.append(details('查看岗位匹配', evidence(d)));
  }
  stage.append(
    details(
      '查看本场资料',
      el('h3', s.job.name),
      el('p', s.job.text),
      el('h3', s.resume.name),
      el('p', s.resume.text),
    ),
  );
  if (top) window.scrollTo(0, 0);
  await library();
}
const careerReady = run(async () => {
  await library();
  counts();
  steps(0);
  if (location.hash.startsWith('#practice-')) {
    const [uid, ...refs] = location.hash.slice(10).split('/');
    const { result } = await api('apply', { op: 'practice', job_id: uid });
    const values = await api('sanitize', {
      job: result.text,
      title: result.title,
      resume: '-',
      label: '-',
    });
    opening = { job_id: uid, text: values.job, title: values.title };
    $('job').value = opening.text;
    $('title').value = opening.title;
    if (refs.length) {
      const { result: profile } = await api('profile', { op: 'list' });
      const picks = profile.rows
        .filter(
          (r) =>
            (refs.includes(r.id) || r.legacy?.some(id => refs.includes(id))) &&
            !r.stale && ['项目经历', '专业技能', '科研成果'].includes(r.group),
        )
        .slice(0, 2);
      if (picks.length) {
        $('label').value = '资料库 · ' + result.company;
        $('resume').value = picks.map((x) => x.text).join('\n');
      }
    }
    counts();
    tell(result.company + ' · 岗位已带入，请核对简历。修改岗位名称或正文会另建独立练习。', true);
  }
  const id = Number(location.hash.slice(1));
  if (Number.isSafeInteger(id) && id > 0) await openSession(id);
});
