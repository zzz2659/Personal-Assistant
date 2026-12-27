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
  const plan = (text) => call('plan', { text, smart: sessionStorage.getItem('smart-route') === 'yes' });
  function toggle(text, checked = false) {
    const label = make('label', '', 'opt'),
      check = make('input');
    check.type = 'checkbox';
    check.checked = checked;
    label.append(check, document.createTextNode(text));
    return { label, check };
  }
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
    dialog.scrollTop = 0;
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
        button('助手与技能', catalog),
        button('工具权限', tools),
        button('刷新', tasks),
      ),
      make('p', '输入 /求职 或 /科研 加上任务可直接交给专属助手。输入 /助手 让模型辅助判断意图。'),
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
        if (r.depends?.length)
          card.append(
            make(
              'small',
              '前置任务 · ' +
                r.depends
                  .map((id) => {
                    const d = rows.find((y) => y.id === id);
                    return d ? d.title + ' / ' + d.term : '已归档';
                  })
                  .join('、'),
            ),
          );
        if (r.order)
          card.append(
            make(
              'p',
              r.order
                .map(
                  (x) =>
                    ({
                      source: r.name === 'refresh' ? '检索官网' : '本地岗位',
                      filter: '匹配',
                      profile: '资料',
                      focus: '面试重点',
                    })[x],
                )
                .join(' → '),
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
  async function schedule(p) {
    const g = view(p.title);
    const choices = (await call('tasks', { op: 'list' })).filter(
      (x) => !x.repeat && !['failed', 'cancelled'].includes(x.state),
    );
    if (g !== gen) return;
    const deps = make('details');
    deps.append(make('summary', '前置任务 · 全部完成后再开始'));
    const toggles = choices.map((x) => {
      const t = toggle(x.title + ' · ' + x.term + ' · ' + stamp(x.due));
      deps.append(t.label);
      return [x.id, t.check];
    });
    deps.hidden = !choices.length;
    const order = select('工作流步骤', [
      '先匹配资料，再生成面试重点',
      '先生成重点，再匹配资料',
      '只匹配资料',
      '只生成面试重点',
      '仅筛选岗位',
    ]);
    const optional = [['profile', 'focus'], ['focus', 'profile'], ['profile'], ['focus'], []];
    const stages = () => ['source', 'filter', ...optional[order.selectedIndex]];
    const tip = make('p', p.steps.join(' → '));
    order.onchange = () =>
      (tip.textContent = stages()
        .map((x, i) => (i === 0 ? p.steps[0] : p.labels[x]))
        .join(' → '));
    const topic = select('实习方向', p.topics),
      freq = select('执行频率', ['立即执行', '指定时间', '每天']),
      at = make('input');
    topic.value = p.term;
    at.type = 'datetime-local';
    at.hidden = true;
    at.setAttribute('aria-label', '首次执行时间');
    freq.onchange = () => {
      at.hidden = freq.selectedIndex === 0;
      deps.hidden = freq.selectedIndex === 2 || !choices.length;
    };
    content.append(
      tip,
      order,
      deps,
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
              order: stages(),
              depends: deps.hidden ? [] : toggles.filter((x) => x[1].checked).map((x) => x[0]),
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
  async function memory(group = '全部', query = '') {
    const g = view('长期记忆');
    if (query) content.append(make('p', '正在本机检索…'));
    let data;
    try {
      data = await call('memory', { op: query ? 'search' : 'list', category: group, query });
    } catch (e) {
      if (g === gen) {
        content.replaceChildren(button('返回记忆', () => memory()));
        status.textContent = e.message;
      }
      return;
    }
    if (g !== gen) return;
    content.replaceChildren();
    if (g !== gen) return;
    const topic = select('默认实习方向', data.topics),
      note = make('textarea'),
      save = button('保存笔记', () => write('笔记', note.value, editing), 'accent');
    const filter = select('筛选分类', ['全部', ...data.categories]),
      category = select('笔记分类', data.categories),
      search = make('input');
    search.type = 'search';
    search.placeholder = '用含义搜索本机记忆';
    search.maxLength = 180;
    search.value = query;
    filter.value = group;
    if (group !== '全部') category.value = group;
    let editing;
    const pref = data.rows.find((x) => x.kind === '方向');
    if (pref) topic.value = pref.text;
    async function write(kind, text, r) {
      if (!text.trim()) throw Error('请填写内容。');
      await call('memory', {
        op: 'save',
        category: category.value,
        kind,
        text,
        ...(r ? key(r) : {}),
        confirmed: true,
      });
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
        filter,
        search,
        button('检索记忆', () => memory(filter.value, search.value.trim())),
        button('全部记忆', () => memory()),
      ),
      ...(query || group !== '全部'
        ? []
        : [
            row(
              topic,
              button('保存默认方向', () => write('方向', topic.value, pref)),
            ),
          ]),
      row(make('span', '笔记分类'), category),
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
    if (!data.rows.length) content.append(make('p', '当前分类暂无记忆。'));
    for (const r of data.rows) {
      const card = make('article'),
        actions = row();
      if (r.kind === '笔记')
        actions.append(
          button('编辑', () => {
            editing = r;
            category.value = r.category;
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
      card.append(make('small', r.category + (r.score != null ? ' · 语义相似度 ' + r.score : '')));
      card.append(make('div', r.kind + ' · ' + r.text), actions);
      content.append(card);
    }
  }

  async function tools() {
    const g = view('工具权限'),
      items = await call('tools', { op: 'list' });
    if (g !== gen) return;
    content.append(
      button('返回任务', tasks),
      make(
        'p',
        '以下开关控制工作流和子助手的工具。停用后下次调用生效，不能授予投递、发送或系统命令权限。',
      ),
    );
    for (const x of items)
      content.append(
        row(
          make('b', x.title),
          make('small', x.name),
          button(x.enabled ? '停用' : '启用', async () => {
            await call('tools', { op: 'set', name: x.name, confirmed: true, enabled: !x.enabled });
            await tools();
          }),
        ),
      );
  }
  async function catalog() {
    const g = view('助手与技能'),
      data = await call('catalog', {});
    if (g !== gen) return;
    const smart = toggle(
      '本次窗口对未匹配的指令显示模型分流预览',
      sessionStorage.getItem('smart-route') === 'yes',
    );
    smart.check.onchange = () =>
      sessionStorage.setItem('smart-route', smart.check.checked ? 'yes' : 'no');
    content.append(
      row(button('返回任务', tasks), button('重新扫描', catalog)),
      smart.label,
      make(
        'p',
        '已加载 ' +
          data.skills.length +
          ' 个业务技能，跳过 ' +
          data.rejected +
          ' 个。选择后可预览指令和材料。',
      ),
    );
    for (const x of data.skills) {
      const card = make('article');
      card.append(
        make('b', x.name),
        make('p', x.description),
        button('使用技能', () => specialist({ domain: x.domain, selected: x.name, text: '' })),
      );
      content.append(card);
    }
  }
  function specialist(p) {
    const g = view(p.domain === 'career' ? '求职助手' : '科研助手');
    const material = make('textarea'),
      local = toggle('从本次材料提取本地线索'),
      preview = make('section');
    material.placeholder = '输入问题或粘贴资料';
    material.setAttribute('aria-label', '本次材料');
    material.value = p.text;
    material.maxLength = 10000;
    material.oninput = local.check.onchange = () => preview.replaceChildren();
    content.append(
      make('b', p.selected || (p.domain === 'career' ? 'career-advisor' : 'research-reader')),
      make('p', '本次任务独立处理，只发送预览中的内容。不会附带聊天记录或长期记忆。'),
      material,
      local.label,
      row(
        button(
          '预览助手请求',
          async () => {
            if (!material.value.trim()) throw Error('请填写任务。');
            const args = {
              model,
              domain: p.domain,
              skill: p.selected || '',
              text: material.value,
              local: local.check.checked,
            };
            const info = await call('delegate', { op: 'preview', ...args });
            if (g !== gen || material.value !== args.text || local.check.checked !== args.local) return;
            const detail = make('details');
            detail.append(make('summary', '查看完整技能指令'), make('article', info.instruction));
            preview.replaceChildren(
              detail,
              make('article', info.text),
              button(
                '确认发送给 ' + info.model,
                async () => {
                  status.textContent = '助手正在处理…';
                  const out = await call('delegate', {
                    op: 'run',
                    ...args,
                    ticket: info.ticket,
                    consent: true,
                  });
                  if (g !== gen) return;
                  status.textContent = '';
                  preview.replaceChildren(
                    make('article', out.text),
                    button('复制结果', () => copy(out.text)),
                  );
                },
                'accent',
              ),
            );
          },
          'accent',
        ),
        button('选择技能', catalog),
        button('返回任务', tasks),
      ),
      preview,
    );
  }
  function ordinary(text) {
    dialog.close();
    $('input').value = '/聊天 ' + text;
    controls();
  }
  function classify(text) {
    const g = view('模型辅助分流'),
      input = make('textarea');
    input.value = text;
    input.maxLength = 6000;
    const selected = model;
    content.append(
      make('p', '当前模型 ' + selected + ' 只判断任务类型。请核对以下文字，分类后仍需单独确认执行。'),
      input,
      row(
        button(
          '确认判断意图',
          async () => {
            const value = input.value.trim();
            if (!value || value.length > 6000) throw Error('请填写 1 至 6000 字的任务。');
            status.textContent = '判断意图中…';
            const target = await call('classify', { model: selected, text: value, consent: true });
            if (g !== gen) return;
            status.textContent = '';
            if (target.skill === 'chat') {
              status.textContent = target.failed
                ? '模型未返回有效分类，请手动选择。'
                : '建议使用普通聊天。';
              return;
            }
            await present(target, value);
          },
          'accent',
        ),
        button('选择技能', catalog),
        button('改为普通聊天', () => ordinary(input.value)),
      ),
    );
  }
  async function present(p, text) {
    if (p.skill === 'specialist') return specialist(p);
    if (p.skill === 'catalog') return catalog();
    if (p.skill === 'classify') return classify(p.text);
    if (p.skill === 'workflow') {
      await schedule(p);
      content.append(button('改为普通聊天', () => ordinary(text)));
      return;
    }
    if (p.skill === 'agent') return /记忆|记住/.test(text) ? memory() : tasks();
    view(p.title);
    content.append(
      make('p', '已匹配 ' + p.skill + '。打开后请核对资料。'),
      row(
        link('打开' + p.title + ' →', p.path),
        button('改为普通聊天', () => ordinary(text)),
      ),
    );
  }
  window.routeAssistant = async (text) => {
    const p = await plan(text);
    if ($('input').value.trim() !== text) return true;
    if (!p) return false;
    await present(p, text);
    return true;
  };
  $('agentOpen').onclick = () => tasks().catch((e) => (status.textContent = e.message));
  if (location.hash === '#tasks') $('agentOpen').click();
})();
