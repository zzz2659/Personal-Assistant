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

  async function send(kind, items) {
    if (!items.length || items.some(i => !i.text.trim())) throw Error('请选择岗位并核对消息内容。');
    let p;
    try {
      p = await bossTask('preview', data.revision, {kind, items});
      if (p.revision !== data.revision) await reload();
      notice();
    } catch (e) {
      data = await load();
      draw(false);
      throw e;
    }
    const title = {hello: '依次打招呼', reply: '发送回复', resume: '发送简历'}[kind];
    const review = box('boss-review');
    for (const r of p.skipped) review.append(box('boss-warning',
      el('b', '已跳过 · ' + label(r)), el('p', r.reason)));
    if (!p.items.length) {
      await confirmView('没有可发送的岗位', '以下岗位均已跳过，未发送消息。', review, '知道了');
      return;
    }
    for (const r of p.items) review.append(box('', el('b', label(r)), el('p', r.text)));
    const hint = kind === 'hello'
      ? '官网可能先发送默认招呼，遇到已有消息将暂停核对。仅联系以下招聘者，不附简历。'
      : '此次授权只对下方接收人和内容有效。';
    if (!await confirmView(title + ' · ' + p.items.length, 'BOSS 账号 ' + p.user + '。' + hint,
                           review, '确认' + title)) return;
    const stop = el('button', '停止后续发送');
    stop.onclick = async () => {
      await load('stop');
      stop.textContent = '已请求停止，当前操作可能已发出';
    };
    body.replaceChildren(heading('正在' + title, '请勿操作独立 Edge 窗口。发送结果不明确时将暂停。'), stop);
    try {
      data = await mutation('send', {ticket:p.ticket});
      if (kind === 'hello') tab = '已沟通';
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
    if (!rows.length) {
      const tip = !data.bound ? '先在独立 Edge 窗口登录你的 BOSS 账号。'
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
    const review = tab === '今日推荐' ? action('去待确认', () => {
      tab = '待确认'; draw(); window.scrollTo(0, 0);
    }, 'solid') : action('预览招呼语', () => send('hello',
      fresh.filter(r => selected.has(r.id)).map(r => ({id:r.id,text:edits.get(r.id) ?? r.draft}))), 'solid');
    const update = () => {
      count.textContent = '已选 ' + selected.size + ' 个岗位';
      review.disabled = !selected.size;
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
      body.append(el('small', '预览时自动核对接收人，无法确认的岗位会跳过。确认后才会发送。'));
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
        el('small', [r.city, r.salary, r.recruiter].filter(Boolean).join(' · ')),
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
        draft.oninput = () => edits.set(r.id, draft.value);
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
