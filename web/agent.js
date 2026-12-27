'use strict';
(() => {
  const make = (tag, text = '', cls = '') => {
    const e = document.createElement(tag);
    e.textContent = text;
    e.className = cls;
    return e;
  };
  const dialog = make('dialog', '', 'agent'),
    content = make('div'),
    status = make('p', '', 'agent-status'),
    title = make('h2', '任务与记忆');
  dialog.id = 'agentPanel';
  dialog.setAttribute('aria-label', '任务与记忆');
  status.setAttribute('role', 'alert');
  const row = (...children) => {
    const e = make('div', '', 'agent-row');
    e.append(...children);
    return e;
  };
  const link = (label, href) => {
    const a = make('a', label);
    a.href = href;
    return a;
  };
  const button = (text, fn, cls = '') => {
    const b = make('button', text, cls);
    b.type = 'button';
    b.onclick = async () => {
      b.disabled = true;
      status.textContent = '';
      try {
        await fn();
      } catch (e) {
        status.textContent = e.message;
      } finally {
        b.disabled = false;
      }
    };
    return b;
  };
  const select = (label, items) => {
    const e = make('select');
    e.setAttribute('aria-label', label);
    for (const i of items) e.add(new Option(i, i));
    return e;
  };
  const call = async (name, input) =>
    (await request('v1/invoke', { action: 'agent.' + name, input })).result;
  const plan = (text) => call('plan', { text });
  let poll,
    gen = 0;
  dialog.append(
    row(
      title,
      button('关闭', () => dialog.close()),
    ),
    status,
    content,
  );
  document.body.append(dialog);
  dialog.onclose = () => {
    clearTimeout(poll);
    gen++;
    content.replaceChildren();
    if (location.hash === '#tasks') history.replaceState(null, '', location.pathname);
  };
  function view(name) {
    clearTimeout(poll);
    title.textContent = name;
    status.textContent = '';
    content.replaceChildren();
    if (!dialog.open) dialog.showModal();
    return ++gen;
  }
  const stamp = (ts) => new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false });
  const key = (r) => ({ id: r.id, revision: r.revision });
  async function tasks() {
    const g = view('任务与记忆');
    const list = make('section');
    content.append(
      row(
        button('查找实习', async () => schedule(await plan('找实习')), 'accent'),
        button('本机匹配', async () => schedule(await plan('筛选本机岗位'))),
        button('长期记忆', () => memory()),
        button('刷新', tasks),
      ),
      make('p', '也可以在聊天框输入“帮我找后端实习”或“开始语音面试”。用 /聊天 前缀可直接交给当前模型。'),
      list,
    );
    async function refresh() {
      const rows = await call('tasks', { op: 'list' });
      if (g !== gen) return;
      const cards = [];
      for (const r of rows) {
        const card = make('article'),
          state = {
            running: '执行中',
            queued: '已排期',
            paused: '已暂停',
            failed: '失败',
            done: '完成',
            cancelled: '已取消',
          }[r.state];
        const actions = row();
        const edit = (op, label) =>
          actions.append(
            button(label, async () => {
              if (['remove', 'cancel'].includes(op) && !confirm('确认' + label + '这项任务？')) return;
              await call('tasks', { op, ...key(r), confirmed: true });
              await tasks();
            }),
          );
        card.append(
          make('b', r.title + ' · ' + r.term),
          make(
            'p',
            [state, r.step, r.repeat ? '每天' : '单次', stamp(r.state === 'queued' ? r.due : r.updated)]
              .filter(Boolean)
              .join(' · '),
          ),
        );
        if (r.result) {
          const out = r.result;
          card.append(
            make(
              'p',
              '检查 ' +
                out.checked +
                ' 个岗位，符合初筛 ' +
                out.total +
                ' 个。' +
                out.warnings.join('。'),
            ),
          );
          for (const item of out.items) {
            const href = '/career#practice-' + [item.job_id, ...item.references].join('/');
            card.append(
              link(item.title + ' ↗', href),
              make(
                'p',
                '匹配分 ' +
                  item.score +
                  ' · ' +
                  (item.focus.join('、') || '待补充经历') +
                  ' · 带入 ' +
                  item.references.length +
                  ' 条相关资料',
              ),
            );
          }
          card.append(link('核对岗位和投递条件 →', '/career#apply'));
        }
        if (['queued', 'running'].includes(r.state)) edit('pause', '暂停');
        if (r.state === 'paused') edit('resume', '恢复');
        if (r.state === 'failed') edit('retry', '重试');
        if (['queued', 'running', 'paused'].includes(r.state)) edit('cancel', '取消');
        else edit('remove', '删除');
        card.append(actions);
        cards.push(card);
      }
      list.replaceChildren(
        ...(cards.length
          ? cards
          : [make('article', '还没有任务。选择「查找实习」查看工作流程和执行时间。')]),
      );
      if (rows.some((x) => x.state === 'running' || x.state === 'queued'))
        poll = setTimeout(
          () => refresh().catch((e) => (status.textContent = e.message)),
          rows.some((x) => x.state === 'running' || x.due <= Date.now() / 1000 + 10) ? 1800 : 15000,
        );
    }
    await refresh();
  }
  function schedule(p) {
    view(p.title);
    const topic = select('实习方向', p.topics),
      freq = select('执行频率', ['立即执行', '指定时间', '每天']),
      at = make('input');
    topic.value = p.term;
    at.type = 'datetime-local';
    at.hidden = true;
    at.setAttribute('aria-label', '首次执行时间');
    freq.onchange = () => (at.hidden = freq.selectedIndex === 0);
    content.append(
      make('p', p.steps.join(' → ')),
      row(topic, freq, at),
      make(
        'p',
        p.name === 'refresh'
          ? '仅向支持的招聘官网查询所选方向。简历和项目资料在本机匹配，不填写或投递。'
          : '只使用本机已核实的当日岗位和资料，不联网。',
      ),
      make('p', '依赖电脑端服务运行，错过的执行在下次启动后补一次。'),
      row(
        button(
          '确认创建任务',
          async () => {
            const data = {
              name: p.name,
              term: topic.value,
              op: 'create',
              confirmed: true,
              repeat: freq.selectedIndex === 2 ? 86400 : 0,
            };
            if (!at.hidden) {
              data.due = Math.floor(new Date(at.value).getTime() / 1000);
              if (!data.due || data.due < Date.now() / 1000) throw Error('请选择未来的本地时间');
            }
            await call('tasks', data);
            await tasks();
          },
          'accent',
        ),
        button('任务列表', tasks),
      ),
    );
  }
  async function memory() {
    const g = view('长期记忆');
    const data = await call('memory', { op: 'list' });
    if (g !== gen) return;
    const topic = select('默认实习方向', data.topics),
      note = make('textarea'),
      save = button('保存笔记', () => write('笔记', note.value, editing), 'accent');
    let editing;
    const pref = data.rows.find((x) => x.kind === '方向');
    if (pref) topic.value = pref.text;
    async function write(kind, text, r) {
      if (!text.trim()) throw Error('请填写内容。');
      await call('memory', { op: 'save', kind, text, ...(r ? key(r) : {}), confirmed: true });
      await memory();
    }
    note.placeholder = '只记录你主动保存的信息，最多 600 字';
    note.maxLength = 600;
    content.append(
      button('返回任务', tasks),
      make(
        'p',
        '默认方向用于没有指定方向的新任务。笔记只在本机加密保存，手动插入输入框后仍需确认发送。删除不会修改已创建的任务或对话。',
      ),
      row(
        topic,
        button('保存默认方向', () => write('方向', topic.value, pref)),
      ),
      note,
      row(
        save,
        button('清空输入', () => {
          note.value = '';
          editing = null;
          save.textContent = '保存笔记';
        }),
      ),
    );
    for (const r of data.rows) {
      const card = make('article'),
        actions = row();
      if (r.kind === '笔记')
        actions.append(
          button('编辑', () => {
            editing = r;
            note.value = r.text;
            note.focus();
            save.textContent = '更新笔记';
          }),
          button('插入聊天框', () => {
            dialog.close();
            insert(r.text);
          }),
        );
      actions.append(
        button('删除', async () => {
          if (confirm('确认删除这条本机记忆？')) {
            await call('memory', { op: 'remove', ...key(r), confirmed: true });
            await memory();
          }
        }),
      );
      card.append(make('div', r.kind + ' · ' + r.text), actions);
      content.append(card);
    }
  }
  window.routeAssistant = async (text) => {
    const p = await plan(text);
    if ($('input').value.trim() !== text) return true;
    if (!p) return false;
    if (p.skill === 'workflow') {
      schedule(p);
      content.append(
        button('改为普通聊天', () => {
          dialog.close();
          $('input').value = '/聊天 ' + text;
          controls();
        }),
      );
    } else if (p.skill === 'agent') {
      if (text.includes('记忆') || text.includes('记住')) await memory();
      else await tasks();
    } else {
      view(p.title);
      content.append(
        make('p', '已匹配 ' + p.skill + '。这条指令未发送给模型，打开后请核对资料。'),
        row(
          link('打开' + p.title + ' →', p.path),
          button('改为普通聊天', () => {
            dialog.close();
            $('input').value = '/聊天 ' + text;
            controls();
          }),
        ),
      );
    }
    return true;
  };
  $('agentOpen').onclick = () => tasks().catch((e) => (status.textContent = e.message));
  if (location.hash === '#tasks') $('agentOpen').click();
})();
