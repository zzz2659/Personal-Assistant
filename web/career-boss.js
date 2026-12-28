'use strict';

async function bossPanel({ body, action, buttons, notice, field, input, pair, list, ai,
                           heading, useJob, manualBoss, login, bossTask }) {
  const load = (op = 'list', extra = {}) => list('boss', { op, ...extra });
  let data = await load(), tab = '今日推荐';
  const selected = new Set(), edits = new Map();
  const mutation = (op, args) => load(op, { revision: data.revision, confirmed: true, ...args });
  const reload = async () => { data = await load(); draw(); };
  const label = r => [r.company, r.title, r.recruiter].filter(Boolean).join(' · ');
  const check = (name, checked) => {
    const n = el('input');
    n.type = 'checkbox';
    n.checked = checked;
    n.setAttribute('aria-label', name);
    return n;
  };
  function settings() {
    const p = data.settings;
    function filled(name, key, n, area = false) {
      const i = input(name, '', n, area);
      i.value = p[key];
      return i;
    }
    const terms = filled('岗位方向', 'terms', 100), city = filled('意向城市', 'city', 60),
      limit = filled('每日上限', 'limit', 2), at = filled('每日时间', 'at', 5),
      year = filled('毕业年份', 'year', 4), facts = filled('简历要点', 'facts', 12000, true);
    city.placeholder = '留空表示全国，多个城市用顿号隔开';
    limit.type = 'number'; limit.min = '1'; limit.max = '50'; year.type = 'number'; at.type = 'time';
    const enabled = check('每日自动筛选', p.enabled);
    facts.placeholder = '留空时使用最新求职档案，也可以手动填写要点用于本机匹配';
    body.replaceChildren(
      heading('筛选设置', '每天只筛选实习岗位。简历仅在本机匹配，搜索时只向 BOSS 提交岗位方向。'),
      pair(field('岗位方向 · 最多 5 个，用顿号分开', terms), field('意向城市', city)),
      pair(field('毕业年份', year), field('每日上限 · 最多 50 个', limit)),
      pair(field('本机时间', at), buttons(enabled, el('span', '每日自动筛选'))),
      field('简历要点 · 留空时跟随求职档案', facts),
      el('p', '首次筛选成功后启用每日推荐。服务运行期间按时执行，当天错过会补跑一次。手动重筛也计入当天上限。'),
      buttons(action('取消', draw), action('保存筛选设置', async () => {
        if (!terms.value.trim() || !limit.checkValidity() || !at.value || !year.value)
          throw Error('请检查岗位方向、上限、毕业年份和执行时间。');
        data = await mutation('settings', {settings: {
          terms: terms.value, city: city.value, facts: facts.value, year: +year.value,
          limit: +limit.value, enabled: enabled.checked, at: at.value,
        }});
        draw();
        notice('设置已保存。新条件用于下一次筛选。', true);
      }, 'solid')),
    );
  }

  let reviewed = null;

  async function checkGreetings() {
    tab = '待确认';
    reviewed = null;
    const items = data.rows.filter(r => r.status === 'new' && selected.has(r.id))
      .sort((a, b) => b.score - a.score)
      .map(r => ({id:r.id, text:edits.get(r.id) ?? r.draft}));
    if (!items.length) { draw(); return; }
    if (items.some(i => !i.text.trim())) {
      draw();
      throw Error('请补全空白招呼语后重新核对。');
    }
    const stop = stopButton();
    body.replaceChildren(heading('正在核对接收人', '请让专用 Edge 窗口保持可见。正在逐岗检查招聘者和已有沟通记录，尚未发送。'), stop);
    try {
      const p = await bossTask('preview', data.revision, {kind:'hello', items});
      if (p.revision !== data.revision) data = await load();
      if (p.revision !== data.revision || p.user !== data.user) throw Error(errors.conflict);
      for (const r of p.skipped) selected.delete(r.id);
      reviewed = p;
      notice();
    } catch (e) {
      data = await load();
      throw e;
    } finally {
      draw(false);
    }
  }

  function stopButton(sending = false) {
    const stop = el('button', sending ? '停止后续发送' : '停止核对');
    stop.onclick = async () => {
      stop.disabled = true;
      try {
        await load('stop');
        stop.textContent = sending ? '已请求停止，当前操作可能已发出' : '正在停止核对…';
      } catch (e) {
        stop.disabled = false;
        notice(e.message);
      }
    };
    return stop;
  }

  function skippedList(skipped) {
    const section = el('details', '', 'boss-skipped');
    section.append(el('summary', '已跳过 ' + skipped.length + ' 个岗位 · 查看原因'));
    for (const r of skipped) section.append(el('p', label(r) + ' · ' + r.reason));
    return section;
  }

  async function sendGreetings() {
    const p = reviewed;
    if (!p?.ticket || p.revision !== data.revision || p.user !== data.user) throw Error(errors.expired);
    const targets = p.items.filter(r => selected.has(r.id));
    const items = targets.map(r => ({id:r.id, text:(edits.get(r.id) ?? r.text).trim()}));
    if (!items.length || items.length !== selected.size || items.some(i => !i.text))
      throw Error('请重新核对所选岗位与招呼语。');
    reviewed = null;
    const bar = el('progress'), detail = el('p'), stop = stopButton(true);
    bar.max = items.length;
    bar.value = 0;
    bar.setAttribute('aria-label', '发送进度');
    detail.setAttribute('aria-live', 'polite');
    const show = (index, count) => {
      bar.value = count;
      detail.textContent = '已发送 ' + count + ' / ' + items.length + ' · ' + label(targets[index - 1]);
    };
    show(1, 0);
    body.replaceChildren(heading('正在依次打招呼', '请让专用 Edge 窗口保持可见，勿操作页面。结果不明时将暂停，未发送的岗位会保留。'),
      box('boss-progress', bar, detail), stop);
    window.scrollTo(0, 0);
    let active = true, timer, failure;
    const poll = async () => {
      try {
        const progress = await load('progress');
        if (active && progress.stage === 'sending' && progress.total === items.length)
          show(progress.index, progress.count);
      } catch { /* The final state comes from the stored records. */ }
      if (active) timer = setTimeout(poll, 600);
    };
    try {
      let ticket = p.ticket;
      stop.disabled = true;
      if (items.length !== p.items.length || items.some((item,i) => item.text !== p.items[i].text)) {
        const revised = await load('preview', {revision:data.revision, kind:'hello', ticket, items});
        ticket = revised.ticket;
      }
      stop.disabled = false;
      timer = setTimeout(poll, 300);
      data = await mutation('send', {ticket});
    } catch (e) {
      failure = e;
      data = await load();
    } finally {
      active = false;
      clearTimeout(timer);
      stop.disabled = true;
    }
    const statuses = new Map(data.rows.map(r => [r.id, r.status]));
    const sent = items.filter(i => ['sent','reply'].includes(statuses.get(i.id))).length;
    const unknown = items.filter(i => statuses.get(i.id) === 'unknown').length;
    tab = sent === items.length ? '已沟通' : '待确认';
    draw(false);
    if (p.skipped.length) body.prepend(skippedList(p.skipped));
    const result = '已发送 ' + sent + ' 个 · 跳过 ' + p.skipped.length + ' 个 · 待核实 ' +
      unknown + ' 个 · 未发送 ' + (items.length - sent - unknown) + ' 个。';
    notice(result + (unknown ? '请先核对官网记录，系统不会自动重发。' : '') +
      (failure ? ' ' + failure.message : ''), !failure && !unknown);
  }

  async function send(kind, items) {
    if (!items[0].text.trim()) throw Error('请核对消息内容。');
    const p = await bossTask('preview', data.revision, {kind, items});
    notice();
    const title = kind === 'reply' ? '发送回复' : '发送简历';
    const review = box('boss-review');
    for (const r of p.items) review.append(box('', el('b', label(r)), el('p', r.text)));
    if (!await confirmView(title + ' · ' + p.items.length,
      'BOSS 账号 ' + p.user + '。此次授权只对下方接收人和内容有效。', review, '确认' + title)) return;
    body.replaceChildren(heading('正在' + title, '请勿操作独立 Edge 窗口。发送结果不明确时将暂停。'), stopButton(true));
    try {
      data = await mutation('send', {ticket:p.ticket});
      notice('本次操作已结束，请核对记录。', true);
    } finally {
      await reload();
    }
  }

  function follow(r, node) {
    if (r.status === 'unknown') {
      node.append(el('b', '发送结果待核实'), el('p', r.message));
      for (const success of [true, false]) {
        const title = success ? '官网已发送' : '官网未发送';
        node.append(action(title, async () => {
          if (await confirmView(title + '？', '请先在官网核实，修改记录不会重新发送。', el('p', label(r)), '确认记录')) {
            data = await mutation('resolve', {id:r.id, success});
            draw();
          }
        }));
      }
      return;
    }
    if (r.status === 'reply') {
      const reply = input('回复 ' + r.recruiter, '核对或编辑回复', 450, true);
      const helper = ai('boss', () => [
        '请根据以下岗位与对方消息，只生成一条简洁的中文回复草稿，缺少事实不要承诺。',
        r.title, r.incoming, data.facts.slice(0, 3000),
      ].join('\n'), 'AI 起草回复');
      helper.querySelector('.tool-result').append(action('带入回复', () => {
        const text = helper.querySelector('textarea').value;
        if (text.length > 450) throw Error('请精简到 450 字以内。');
        reply.value = text;
      }));
      node.append(el('p', r.incoming, 'boss-message'), helper, reply,
        action('核对回复', () => send('reply', [{id:r.id, text:reply.value}]), 'primary'));
    }
    if (r.resume) node.append(el('small', '已发送简历'));
    else {
      const more = el('details'), name = input('简历文件名', '输入官网当前选中的完整文件名', 150);
      more.append(el('summary', '发送简历'), name,
        action('核对简历', () => send('resume', [{id:r.id, text:name.value}])));
      node.append(more);
    }
  }

  async function run(op) {
    if (op === 'scan') {
      const button = body.querySelector('.boss-scan');
      button.textContent = '筛选中…';
      tab = '今日推荐';
      body.querySelector('.boss-warning[data-issue]')?.remove();
      try {
        data = await bossTask('scan', data.revision);
        draw();
        const pending = data.rows.filter(r => r.status === 'new').length;
        const message = '已登录 · 本次读取 ' + data.seen + ' 个岗位，新增 ' + data.added +
          ' 个，今日待选 ' + pending + ' 个。';
        notice(message + (data.shown >= data.settings.limit ? '已达今日推荐上限。' : ''), true);
      } catch (e) {
        data = await load();
        draw(false);
        throw e;
      }
      return;
    }
    notice('正在核对已沟通岗位的回复…', true);
    try {
      data = await mutation(op);
      tab = '收到回复';
      notice();
    } finally {
      await reload();
    }
  }

  function draw(showIssue = true) {
    if (tab !== '待确认' || reviewed?.revision !== data.revision) reviewed = null;
    const recipients = new Map(reviewed?.items.map(r => [r.id, r]) || []);
    const p = data.settings;
    const fresh = data.rows.filter(r => r.status === 'new').sort((a,b) => b.score - a.score);
    const sent = data.rows.filter(r => ['sent','reply'].includes(r.status));
    const replies = sent.filter(r => r.status === 'reply');
    const pending = data.rows.filter(r => r.status === 'unknown');
    for (const id of selected) if (!fresh.some(r => r.id === id)) selected.delete(id);
    const verified = !!data.verified && !!data.user;
    const toolbar = buttons(action(data.bound ? '核验登录 ↗' : '首次登录 ↗', async () => {
      try { data = await login(); draw(); }
      catch (e) { data = await load(); draw(false); throw e; }
    }));
    if (data.bound) toolbar.append(action('筛选设置', settings),
      action('立即筛选', () => run('scan'), 'solid boss-scan'));
    const account = verified ? '已登录 · ' + data.user
      : data.bound ? data.alias + ' · 待核验登录' : '尚未绑定 BOSS 直聘';
    body.replaceChildren(box('row', box('boss-meta', el('b', account), el('small',
      (verified ? '核验于 ' + data.verified + ' · ' : '') +
      (p.enabled ? '每天 ' + p.at : '已暂停') + ' · 最多 ' + p.limit + ' 个实习岗位 · ' + (p.city || '全国'))), toolbar));
    if (data.busy) body.append(buttons(el('span', '任务执行中'), action('刷新进度', reload)));
    if (data.issue && !data.busy && showIssue) {
      const issue = el('p', errors[data.issue] || '上次筛选中断，请重新核对。', 'boss-warning');
      issue.dataset.issue = data.issue;
      body.append(issue);
    }
    if (pending.length) body.append(action(pending.length + ' 条发送结果待核实，前往查看', () => {
      tab = '待确认'; draw();
    }, 'boss-warning'));
    const tabs = buttons();
    tabs.classList.add('boss-tabs');
    for (const name of ['今日推荐','待确认','已沟通','收到回复','手动分析与看板']) {
      const btn = action(name, async () => {
        if (name === '待确认') return checkGreetings();
        tab = name; draw();
        if (name === '手动分析与看板') manualBoss(await list('board'));
      });
      btn.setAttribute('aria-pressed', String(tab === name));
      tabs.append(btn);
    }
    body.append(tabs);
    if (tab === '手动分析与看板') return;
    const metrics = box('boss-counts');
    for (const [title, n] of [['本次发现',data.seen], ['今日待选',fresh.length], ['已沟通',sent.length], ['收到回复',replies.length]])
      metrics.append(box('', el('small', title), el('b', String(n))));
    body.append(metrics);
    const rows = tab === '今日推荐' ? fresh : tab === '待确认'
      ? [...pending,...fresh.filter(r => selected.has(r.id))] : tab === '已沟通' ? sent : replies;
    if (sent.length && ['已沟通','收到回复'].includes(tab))
      body.append(buttons(action('检查回复', () => run('refresh')), el('small', '仅核对已沟通岗位，打开会话可能标为已读。')));
    if (reviewed?.skipped.length) body.append(skippedList(reviewed.skipped));
    if (!rows.length) {
      const tip = reviewed?.skipped.length ? '没有可发送的岗位，未发送任何消息。'
        : !data.bound ? '先在独立 Edge 窗口登录你的 BOSS 账号。'
        : !verified ? '点击「立即筛选」核验登录，验证通过后自动继续。'
        : !data.last ? '点击「立即筛选」，匹配的实习岗位会显示在这里。'
        : tab === '待确认' ? '在今日推荐中勾选要联系的岗位。'
        : tab === '今日推荐' ? '今天没有新的匹配岗位，可检查筛选条件。' : '暂时没有记录。';
      body.append(box('boss-empty', el('b', tip), el('small', p.terms)));
      return;
    }
    const eligible = rows.filter(r => r.status === 'new');
    const all = check('全选', false);
    const count = el('b');
    const checks = new Map();
    const checking = tab === '待确认';
    const review = !checking ? action('去待确认', checkGreetings, 'solid')
      : reviewed ? action('', sendGreetings, 'solid') : action('重新核对接收人', checkGreetings, 'solid');
    const update = () => {
      count.textContent = '已选 ' + selected.size + ' 个岗位';
      review.disabled = !selected.size;
      if (checking && reviewed) {
        const available = eligible.filter(r => recipients.has(r.id) && (edits.get(r.id) ?? r.draft).trim());
        review.textContent = '一键发送（' + available.length + '）';
        review.disabled = !available.length || available.length !== selected.size;
        if (available.length !== selected.size) count.textContent = '请补全招呼语或取消勾选';
      }
      all.checked = !!eligible.length && eligible.every(r => selected.has(r.id));
      all.indeterminate = !!selected.size && !all.checked;
    };
    if (eligible.length && tab === '今日推荐') {
      all.onchange = () => {
        for (const [id, n] of checks) {
          n.checked = all.checked;
          if (n.checked) selected.add(id); else selected.delete(id);
        }
        update();
      };
      body.append(box('row', buttons(all, el('span', '全选')), el('small', '按匹配分排序 · 排除近 30 天已打招呼的岗位')));
    } else if (eligible.length) {
      body.append(el('small', reviewed
        ? '发送账号 ' + reviewed.user + ' · 请核对接收人和招呼语。点击后直接依次发送，不附简历。官网可能先发送默认招呼。'
        : '请重新核对接收人，尚未发送。'));
    }
    const cards = box('boss-list');
    for (const r of rows) {
      const head = box('boss-title');
      if (r.status === 'new') {
        const n = check('选择 ' + label(r), selected.has(r.id));
        n.onchange = () => {
          if (n.checked) selected.add(r.id); else selected.delete(r.id);
          if (tab === '待确认') draw(); else update();
        };
        checks.set(r.id, n);
        head.append(n);
      }
      head.append(el('b', r.company + ' · ' + r.title));
      const row = box('boss-row', box('row', head, el('b', r.score + ' 分', 'boss-score')),
        el('small', [r.city, r.salary, recipients.has(r.id)
          ? '接收人 ' + recipients.get(r.id).recruiter : r.recruiter].filter(Boolean).join(' · ')),
        el('p', r.reason));
      const more = el('details');
      more.append(el('summary', '查看详情'), el('p', r.detail), action('带入模拟面试', () => useJob(r.title, r.detail)));
      const official = action('官网详情 ↗', async () => {
        await mutation('detail', {id:r.id});
      }, 'tool-link');
      const tools = buttons(more, official);
      row.append(tools);
      if (r.status === 'new') {
        const draft = input('招呼语 ' + label(r), '填写打招呼内容', 350, true);
        draft.value = edits.get(r.id) ?? r.draft;
        draft.oninput = () => { edits.set(r.id, draft.value); update(); };
        draft.hidden = tab !== '待确认';
        if (tab === '今日推荐') tools.append(action('编辑招呼语', () => {
          draft.hidden = !draft.hidden;
          if (!draft.hidden) requestAnimationFrame(() => draft.focus());
        }));
        tools.append(action('忽略', async () => { data = await mutation('ignore', {id:r.id}); draw(); }));
        row.append(draft);
      } else follow(r, row);
      cards.append(row);
    }
    body.append(cards);
    if (eligible.length) { update(); body.append(box('row boss-bottom', count, review)); }
  }
  draw();
}
