'use strict';
(() => {
  const panel = $('tools'),
    body = $('toolBody'),
    status = $('toolStatus');
  const titles = {
    profile: '求职资料库',
    apply: '实习投递',
    accounts: '账号与登录',
    boss: 'BOSS 求职助手',
    internships: '官网实习岗位',
    research: '面经与面试计划',
  };
  const official = 'https://www.zhipin.com/web/user/';
  let tab = '',
    pending = false,
    portals = {};
  function notice(text = '', ok = false) {
    status.hidden = !text;
    status.textContent = text;
    status.className = ok ? 'good' : '';
    if (text) window.scrollTo(0, 0);
  }
  async function operate(fn) {
    if (pending) return;
    pending = true;
    notice();
    const controls = [...document.querySelectorAll(
      '#toolBody :is(input, select, button, textarea), #side button:not(#hide), #toolsClose',
    )].filter(
      (n) => !n.disabled,
    );
    controls.forEach((n) => (n.disabled = true));
    try {
      await fn();
    } catch (e) {
      notice(e.message || '未完成，请重试。');
    } finally {
      pending = false;
      controls.forEach((n) => (n.disabled = false));
    }
  }
  function action(text, fn, cls = '') {
    const node = el('button', text, cls);
    node.type = 'button';
    node.onclick = () => operate(fn);
    return node;
  }
  function link(text, url, cls = '') {
    const n = el('a', text, 'tool-link ' + cls);
    n.target = '_blank';
    n.rel = 'noopener noreferrer';
    n.referrerPolicy = 'no-referrer';
    n.href = url;
    return n;
  }
  function input(label, placeholder, limit = 80, area = false) {
    const n = el(area ? 'textarea' : 'input');
    n.placeholder = placeholder;
    n.maxLength = limit;
    n.autocomplete = 'off';
    n.setAttribute('aria-label', label);
    if (area) n.rows = 4;
    return n;
  }
  function field(name, node) {
    const l = el('label', name, 'tool-field');
    l.append(node);
    return l;
  }
  function select(label, opts) {
    const n = el('select');
    n.setAttribute('aria-label', label);
    opts.forEach((v) => n.add(new Option(v, v)));
    return n;
  }
  const pair = (...nodes) => box('tool-pair', ...nodes);
  const buttons = (...nodes) => box('tool-buttons', ...nodes);
  const prefix = (r) => (r ? { id: r.id, revision: r.revision } : {});
  const list = async (name, input = { op: 'list' }) => (await api(name, input)).result;
  async function copy(text) {
    if (!text) throw Error('请先填写内容。');
    await navigator.clipboard.writeText(text);
    notice('已复制到剪贴板。请核对接收位置。', true);
  }
  function heading(title, tip) {
    return box('tool-heading', el('h3', title), el('p', tip));
  }
  function editAccount(data, record) {
    notice();
    const alias = input('账号别名', '如 个人求职', 36);
    const identifier = input('手机号或邮箱', record.masked ? '留空保留 ' + record.masked : '选填，保存后默认遮盖', 120);
    const method = select('登录方式', data.methods);
    alias.value = record.alias;
    method.value = record.method;
    body.replaceChildren(
      heading(record.site + ' · 账号信息', '仅保存登录提示。请勿填写密码或验证码。'),
      pair(field('账号别名', alias), field('登录方式', method)),
      field('手机号或邮箱（可选）', identifier),
      buttons(
        action('返回列表', () => accounts(data)),
        action('保存账号', async () => {
          if (!alias.value.trim()) throw Error('请填写账号别名。');
          accounts(await list('accounts', {
            op: 'save', ...prefix(record), site: record.site, url: record.url,
            alias: alias.value.trim(), method: method.value, identifier: identifier.value.trim() || null,
          }));
          notice('账号信息已保存到本机。', true);
        }, 'solid'),
      ),
    );
    window.scrollTo(0, 0);
  }

  function siteForm(data, record, name = '', address = '') {
    const company = input('官网公司名', '如 未来科技', 40),
      url = input('招聘地址', 'https://…', 260);
    company.value = record?.site || name;
    url.value = record?.url || address;
    const hints = box('tool-heading');
    body.replaceChildren(
      heading(
        record ? '编辑招聘官网' : '添加招聘官网',
        '只需公司名称和公开的 HTTPS 入口。请从企业主页核对域名，不要填写邀请链接或含参数的登录地址。',
      ),
      field('公司名称', company),
      field('招聘地址', url),
      buttons(
        action('返回列表', () => accounts(data)),
        action('查找官网', async () => {
          const name = company.value.trim();
          if (!name) throw Error('请先填公司名称。');
          if (
            !(await confirmView(
              '查找招聘官网',
              '仅将以下公司名称和校园招聘关键词交给公开搜索服务。',
              el('p', name),
              '开始查找',
            ))
          )
            return;
          notice('正在查找招聘入口…', true);
          const result = await api('search', { kind: 'careerSite', company: name, consent: true });
          notice();
          hints.replaceChildren(
            el('b', result.rows.length ? '搜索结果 · 需核对域名' : '未找到可靠入口，请从企业主页查找。'),
          );
          for (const hit of result.rows)
            hints.append(
              box(
                'portal-row',
                box('', el('b', hit.title), el('small', hit.url)),
                action('填入地址', () => {
                  url.value = hit.url;
                }),
              ),
            );
        }),
        action(
          '保存官网',
          async () => {
            if (!company.value.trim() || !url.value.trim()) throw Error('请填写公司名称和招聘地址。');
            if (
              !(await confirmView(
                '核对招聘官网',
                '请确认这是企业官网提供的招聘入口。',
                el('p', company.value.trim() + ' · ' + url.value.trim()),
                '已核对',
              ))
            )
              return;
            accounts(
              await list('accounts', {
                op: 'saveSite',
                ...prefix(record),
                confirmed: true,
                site: company.value.trim(),
                url: url.value.trim(),
              }),
            );
            notice('官网已保存，也可在「官网实习岗位」中选择。', true);
          },
          'solid',
        ),
      ),
      hints,
    );
    window.scrollTo(0, 0);
  }

  function findCompanies(data) {
    const direction = select('实习方向', ['全部方向', ...data.directions]);
    const names = input('公司名单', '例如 美团、商汤、小米。只填写公司名，换行或顿号分隔。', 2000, true);
    const results = box('company-results');
    const collect = async (companies, hits = null) => {
      if (!companies.length && !hits) throw Error('请先输入公司名称或从看板带入。');
      if (companies.length > 100) throw Error('每次最多整理 100 家公司。');
      if (companies.length) data = await list('accounts', { op: 'collect', companies, confirmed: true });
      const { added = [], existing = [], pending = [] } = companies.length ? data.report : {};
      results.replaceChildren(
        heading(
          '新增 ' +
            added.length +
            ' 家 · 已有 ' +
            existing.length +
            ' 家 · 待核对 ' +
            pending.length +
            ' 家',
          '仅加入已核实的招聘入口。岗位是否开放、毕业届别和出勤要求仍需到官网确认。',
        ),
      );
      if (added.length) results.append(el('p', '新增 · ' + added.join('、')));
      if (existing.length) results.append(el('p', '已有 · ' + existing.join('、')));
      for (const name of pending)
        results.append(
          box(
            'portal-row',
            el('b', name),
            action('查找并核对官网', () => siteForm(data, null, name)),
          ),
        );
      results.append(buttons(action('查看招聘官网', () => accounts(data), 'primary')));
      if (hits) {
        results.append(
          el(
            'p',
            '本次实时检索匹配 ' +
              hits.rows.length +
              ' 条' +
              (hits.partial ? '，部分来源不可用' : '') +
              '。同时使用已整理的 BOSS 线索，未识别的公司可填入上方名单。',
          ),
        );
        for (const hit of hits.rows) results.append(link(hit.title + ' ↗', hit.url));
      }
      notice();
      results.scrollIntoView({ block: 'nearest' });
    };
    body.replaceChildren(
      heading(
        '从 BOSS 找公司',
        '全国 · 不限城市。按方向检索公开搜索索引，并合并已核对的公司目录。不会访问你的登录页、投递或发消息。',
      ),
      pair(
        field('实习方向', direction),
        buttons(
          action(
            '检索并添加官网',
            async () => {
              const term = direction.value;
              notice('正在检索公开索引并整理公司…', true);
              let hits;
              try {
                hits = await api('search', { kind: 'bossIndex', term, consent: true });
              } catch (e) {
                hits = { rows: [], partial: true };
              }
              const known = Object.keys(data.leads).filter(
                (n) => term === '全部方向' || data.leads[n].split(' ').includes(term),
              );
              await collect([...new Set([...known, ...hits.rows.flatMap((r) => r.companies)])], hits);
            },
            'solid',
          ),
        ),
      ),
      el('small', '仅发送所选方向、实习生和 BOSS 域名给搜索服务。检索结果会与已保存的官网去重。'),
      buttons(
        action('复制 Codex 检索指令', () =>
          copy(
            '$career-accounts 请通过 BOSS 公开索引查找全国' +
              (direction.value === '全部方向' ? data.directions.join('、') : direction.value) +
              '方向的实习线索。逐家从企业官网核实招聘入口，新增到本机求职助手并去重。请列出来源和待核对条件，不登录、不联系、不投递。',
          ),
        ),
        el('small', '搜索结果少时，可粘贴到 Codex 继续核对。'),
      ),
      field('也可以单独按公司添加 · 仅在本机匹配', names),
      buttons(
        action('返回列表', () => accounts(data)),
        action('从投递看板带入', async () => {
          const board = await list('board');
          const entries = [
            ...new Set(board.rows.filter((r) => r.stage !== '已结束').map((r) => r.company)),
          ];
          if (!entries.length) throw Error('看板中还没有进行中的公司。');
          names.value = [names.value.trim(), ...entries].filter(Boolean).join('\n');
        }),
        action(
          '按名单添加官网',
          () =>
            collect(
              names.value
                .split(/[\n,，、;；]+/)
                .map((n) => n.trim())
                .filter(Boolean),
            ),
          'primary',
        ),
      ),
      results,
    );
    window.scrollTo(0, 0);
  }
  async function launch(site, url, account, refresh = true) {
    const next = await list('accounts', {
      op: 'launch',
      confirmed: true,
      ...(account ? prefix(account) : { site, url }),
    });
    if (refresh) accounts(next);
    notice(
      '已请求打开 ' +
        site +
        ' · ' +
        (account?.alias || '个人求职') +
        '。请在独立 Edge 窗口确认身份，按官网提示登录。',
      true,
    );
  }
  function accounts(data) {
    const previousSearch = body.querySelector('[aria-label="筛选官网"]')?.value || '';
    portals = data.portals;
    const search = input('筛选官网', '搜索公司、方向或域名', 60);
    search.type = 'search';
    search.value = previousSearch;
    const catalog = box('site-catalog');
    const count = el('h3');
    const empty = el('p', '没有匹配的官网，试试其他关键词。');
    body.replaceChildren(
      el('p', '每个官网使用一个独立的 Edge 登录环境。已配置表示本机已建立记录，登录状态请在官网确认。'),
      box('site-toolbar', buttons(
        action('＋ 添加官网', () => siteForm(data), 'solid'),
        action('从 BOSS 找公司', () => findCompanies(data)),
      ), search),
      count, catalog, empty,
    );
    window.scrollTo(0, 0);
    // 网申或旧版本创建的账号可能没有对应的收藏入口。
    const entries = new Map(Object.entries(portals).map(([name, url]) => [url, name]));
    for (const r of data.rows) if (!entries.has(r.url)) entries.set(r.url, r.site);
    for (const [url, name] of entries) {
      const saved = data.sites.find((s) => s.url === url);
      const assigned = data.rows.filter((r) => r.url === url);
      const record = assigned.length === 1 ? assigned[0] : null;
      const conflict = assigned.length > 1;
      const host = new URL(url).hostname;
      const info = box('site-name', el('b', name), el('small', host));
      if (saved?.source)
        info.append(el('small', saved.directions + ' · ' + saved.checked), link('BOSS 公开线索 ↗', saved.source));
      const state = el('span', conflict ? '需核对' : record ? '已配置' : '未配置', 'site-state');
      if (record) state.classList.add('configured');
      const menu = buttons();
      const options = el('details', '', 'site-options');
      const toggle = el('summary', conflict ? '核对记录' : '···');
      toggle.setAttribute('aria-label', name + ' 更多操作');
      const items = box('site-actions');
      options.append(toggle, items);
      if (!conflict)
        menu.append(action(record ? '进入官网 ↗' : '首次登录 ↗', () => launch(name, url, record), 'primary'));
      if (record) {
        items.append(
          el('small', record.alias + (record.masked ? ' · ' + record.masked : '')),
          action('重新登录', () => launch(name, url, record)),
          action('编辑账号', () => editAccount(data, record)),
        );
        if (record.masked) items.append(action('复制账号', async () =>
          copy((await list('accounts', { op: 'copy', ...prefix(record), confirmed: true })).identifier)));
      }
      for (const r of assigned) {
        items.append(action(conflict ? '解除绑定 · ' + r.alias + ' ' + r.masked : '解除绑定', async () => {
          if (await confirmView(
            '解除本机绑定？',
            '请先在独立窗口退出网站。解除绑定不会注销网站账号或清除 Edge 资料。下次绑定会使用新的目录。',
            el('p', r.site + ' · ' + r.alias + ' ' + r.masked), '确认解除',
          )) accounts(await list('accounts', { op: 'remove', ...prefix(r), confirmed: true }));
        }, 'danger'));
      }
      if (saved && !assigned.length) {
        if (!saved.source) items.append(action('编辑官网', () => siteForm(data, saved)));
        items.append(action('移除官网', async () => {
          if (await confirmView('移除招聘入口？', '移除后可重新添加。', el('p', name), '确认移除'))
            accounts(await list('accounts', { op: 'dropSite', confirmed: true, ...prefix(saved) }));
        }, 'danger'));
      }
      if (items.childElementCount) menu.append(options);
      const row = box('portal-row', info, state, menu);
      row.dataset.filter = (name + ' ' + url + ' ' + (saved?.directions || '')).toLowerCase();
      catalog.append(row);
    }
    search.oninput = () => {
      const term = search.value.trim().toLowerCase().replace('3d重建', '三维重建');
      let shown = 0;
      for (const row of catalog.children) {
        row.hidden = !row.dataset.filter.includes(term);
        if (!row.hidden) shown++;
      }
      empty.hidden = !!shown;
      count.textContent = '招聘官网 · ' + shown;
    };
    search.oninput();
  }
  document.addEventListener('click', (event) => {
    for (const menu of body.querySelectorAll('.site-options[open]')) {
      if (!menu.contains(event.target) || event.target.closest('button')) menu.open = false;
    }
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') body.querySelectorAll('.site-options[open]').forEach(m => m.open = false);
  });
  function ai(kind, material, caption) {
    const model = picker(),
      out = input('结果', '可编辑生成的内容', 16000, true);
    out.rows = 8;
    const result = box('tool-result', out, buttons(action('复制结果', () => copy(out.value))));
    result.hidden = true;
    const button = action(
      caption,
      async () => {
        const text = material().trim();
        if (!text || text.length > 9500) throw Error('请填写资料，发送内容合计不超过 9500 字。');
        const req = { skill: kind, text, model: model.value };
        const preview = await api('skillPreview', req);
        if (
          !(await confirmView(
            '确认发送给 ' + preview.model,
            '仅发送下方材料。请检查个人信息与保密内容，模型调用可能消耗额度。',
            el('pre', preview.text),
            '确认发送',
          ))
        )
          return;
        notice('正在生成，请稍候…', true);
        out.value = (await api('skillRun', { ...req, ticket: preview.ticket, consent: true })).text;
        notice();
        result.hidden = false;
        result.scrollIntoView({ block: 'nearest' });
      },
      'solid',
    );
    return box('tool-ai', buttons(model, button), result);
  }
  function board(data) {
    const group = box('tool-section');
    const company = input('记录公司', '公司名称', 60),
      role = input('记录职位', '职位、团队或编号', 100),
      stage = select('进度', data.stages),
      note = input('下次跟进', '下一步或日期（选填）', 240);
    let edit = null;
    const clear = () => {
      edit = null;
      company.value = role.value = note.value = '';
      stage.selectedIndex = 0;
      save.textContent = '添加到看板';
    };
    const refresh = async (params) => {
      group.replaceWith(board(await list('board', params)));
      notice('已更新本机投递记录。', true);
    };
    const save = action(
      '添加到看板',
      () =>
        refresh({
          op: 'save',
          ...prefix(edit),
          company: company.value,
          role: role.value,
          stage: stage.value,
          note: note.value,
        }),
      'solid',
    );
    group.append(
      heading('投递看板', '记录实际进度，生成草稿不会改变投递状态。'),
      pair(field('公司', company), field('职位', role)),
      pair(field('进度', stage), field('下次跟进', note)),
      buttons(action('重置', clear), save),
    );
    for (const r of data.rows) {
      group.append(
        box(
          'portal-row',
          box('', el('b', r.company + ' · ' + r.role), el('p', r.stage + '  ' + r.note)),
          buttons(
            ...(r.job_id ? [link('语音练习 ↗', '/career#practice-' + r.job_id)] : []),
            action('更新', () => {
              edit = r;
              company.value = r.company;
              role.value = r.role;
              stage.value = r.stage;
              note.value = r.note;
              save.textContent = '保存进度';
              company.focus();
            }),
            action('移除', async () => {
              if (
                await confirmView(
                  '移除投递记录？',
                  '只影响本机看板。',
                  el('p', r.company + ' · ' + r.role),
                  '确认移除',
                )
              )
                await refresh({ op: 'remove', ...prefix(r), confirmed: true });
            }),
          ),
        ),
      );
    }
    return group;
  }
  function boss(data) {
    const job = input('BOSS 岗位', '粘贴你选择的职位和要求', 4000, true),
      facts = input('个人事实', '只填写已确认的技能、经历与出勤条件', 3000, true);
    const msg = input('对方消息', '需要回复时，粘贴去掉联系方式的必要片段', 1800, true);
    const screen = box('');
    const mode = select('沟通类型', ['打招呼', '回复对方']);
    body.append(
      box(
        'panel row',
        box('', el('b', 'BOSS 直聘'), el('p', '在官网完成扫码或验证，回到这里粘贴所选材料。')),
        buttons(
          action(
            '进入 BOSS 直聘 ↗',
            async () => {
              const data = await list('accounts');
              const choices = data.rows.filter((r) => r.url === official);
              if (choices.length > 1) {
                notice('请在「账号与登录」中核对旧记录，仅保留一个 BOSS 绑定。');
                return;
              }
              await launch('BOSS 直聘', official, choices[0], false);
            },
            'primary',
          ),
          link('从 BOSS 找公司 ↗', '/career#companies'),
        ),
      ),
      heading('岗位筛选与沟通', '只处理你提供的材料。草稿需本人检查后在官网发送。'),
      pair(field('职位与要求', job), field('简历要点', facts)),
      profilePicker({ action, select, list, buttons, copy, notice }, facts),
      buttons(
        action('本机筛选', async () => {
          const data = await api('screen', { job: job.value, facts: facts.value });
          screen.replaceChildren(evidence(data));
        }),
        action('带入模拟面试', () => useJob('', job.value)),
      ),
      screen,
      field('沟通类型', mode),
      field('对方消息（可选）', msg),
      ai(
        'boss',
        () => {
          if (
            !job.value.trim() ||
            !facts.value.trim() ||
            (mode.selectedIndex === 1 && !msg.value.trim())
          )
            throw Error('请补充职位、简历要点，回复时还需要对方消息。');
          return [
            '任务 · ' + mode.value + '，只给一条可编辑草稿及必要的待核对项',
            '岗位 · ' + job.value,
            '事实 · ' + facts.value,
            mode.selectedIndex ? '消息 · ' + msg.value : '',
          ].join('\n');
        },
        '生成草稿',
      ),
      board(data),
    );
  }
  async function useJob(title, text) {
    if (!text.trim()) throw Error('请先填写职位材料。');
    if (
      (current || $('job').value) &&
      !(await confirmView(
        '带入岗位信息',
        '将打开新练习，替换当前编辑区的岗位。已保存的记录不变。',
        el('p', title || text.slice(0, 80)),
        '继续',
      ))
    )
      return;
    if (current) reset(current);
    $('jobs').value = '';
    $('title').value = title.slice(0, 80);
    $('job').value = text.slice(0, 6000);
    counts();
    returnToPractice();
    $('title').focus();
  }

  function discovery(kind) {
    const jobs = kind === 'internships';
    const site = select('官网', [...Object.keys(portals).filter((n) => n !== 'BOSS 直聘'), '其他公司']);
    const company = input('公司关键词', '公司名称', 32),
      url = input('招聘官网', 'https://…', 260),
      term = input('公开岗位关键词', '如 Java 后端 北京', 56);
    const sourceLink = box('tool-buttons'),
      items = box(''),
      material = input(
        '资料包',
        jobs
          ? '加入检索结果，或粘贴从官网核对过的职位详情和链接。'
          : '加入面经线索，或粘贴已核实的公开题目、来源链接与时间。',
        6500,
        true,
      );
    const needs = input(
      '目标与偏好',
      jobs
        ? '填写筛选条件，如城市、毕业届别、出勤天数。'
        : '填写面试轮次、时间预算、JD 和已脱敏的项目要点。',
      2600,
      true,
    );
    const update = () => {
      const preset = Object.hasOwn(portals, site.value);
      company.value = preset ? site.value : '';
      url.value = preset ? portals[site.value] : '';
      company.readOnly = url.readOnly = preset;
      sourceLink.replaceChildren();
      if (preset) sourceLink.append(link('招聘官网 ↗', url.value));
      items.replaceChildren();
    };
    site.onchange = update;
    update();
    const handoff = action('复制 Codex 检索指令', async () => {
      if (!company.value.trim() || !term.value.trim()) throw Error('请填写公开公司和岗位关键词。');
      const instruction =
        (jobs ? '$career-internships ' : '$career-interview-research ') +
        '请联网核对 ' +
        company.value.trim() +
        ' · ' +
        term.value.trim() +
        (jobs
          ? ' 的实习岗位，请限定在已核实的招聘官网，按编号去重。'
          : ' 的招聘流程、面经和候选人回忆题，区分回忆题与自拟题。') +
        '请提供可复查的原文链接、时间和适用范围。';
      if (
        await confirmView(
          '复制给 Codex',
          '只复制到剪贴板，由你决定是否在 Codex 中发送。',
          el('p', instruction),
          '复制指令',
        )
      )
        await copy(instruction);
    });
    const search = action(
      '联网检索',
      async () => {
        const params = {
          company: company.value.trim(),
          site: url.value.trim(),
          term: term.value.trim(),
          kind,
          consent: true,
        };
        if (!params.company || !params.term || (jobs && !params.site))
          throw Error('请补充公司、岗位关键词和招聘官网。');
        if (
          !(await confirmView(
            '确认公开检索',
            '向必应及 Hermes 搜索组件提交以下公开关键词。不会附带简历、账号或资料包。',
            el(
              'p',
              [
                params.company,
                params.term,
                params.site ? new URL(params.site).hostname : '',
                jobs ? '实习生招聘' : '面试流程、面经与面试题',
              ].join(' · '),
            ),
            '开始检索',
          ))
        )
          return;
        items.replaceChildren();
        notice('正在检索公开资料…', true);
        const data = await api('search', params);
        notice(
          data.date +
            ' · ' +
            (data.partial ? '部分来源不可用。' : '') +
            (data.rows.length
              ? '找到 ' + data.rows.length + ' 条去重线索，摘要需要打开原文核对。'
              : '没有可信的匹配结果。可从官网核对或补充材料，不能据此判断岗位下架。'),
          true,
        );
        const filter = input('筛选检索结果', '在标题和摘要内筛选', 64);
        const hits = box('');
        function draw() {
          hits.replaceChildren();
          for (const row of data.rows) {
            if (
              !(row.title + ' ' + row.summary).toLowerCase().includes(filter.value.trim().toLowerCase())
            )
              continue;
            const text = [
              params.company + ' · ' + row.label + ' · ' + data.date + ' 检索摘要',
              row.title,
              row.url,
              row.summary,
            ].join('\n');
            const add = action('加入资料', () => {
              if (material.value.includes(row.url)) throw Error('已在资料包中。');
              if (material.value.length + text.length + 2 > 6500) throw Error('资料较长，请先精简。');
              material.value = (material.value + '\n\n' + text).trim();
              add.textContent = '已加入';
            });
            const links = buttons(link('核对原文 ↗', row.url), add);
            if (jobs) links.append(action('带入模拟面试', () => useJob(row.title, text)));
            hits.append(
              box(
                'tool-hit',
                el('small', row.label + ' · ' + new URL(row.url).hostname),
                el('b', row.title),
                el('p', row.summary),
                links,
              ),
            );
          }
        }
        if (data.rows.length) {
          filter.oninput = draw;
          draw();
          items.append(filter, hits);
        }
      },
      'solid',
    );
    body.append(
      heading(
        jobs ? '实习生职位检索' : '面试流程与候选人经验',
        jobs
          ? '仅保留指定官网域名的结果。可切换公司，多次加入资料再统一筛选。'
          : '区分官方流程、候选人回忆和自拟题。没有原文证据时，只作为线索。',
      ),
      pair(field('官网', site), field('公司', company)),
      field('招聘官网' + (jobs ? '' : '（可选）'), url),
      field('公开岗位关键词', term),
      box('row', sourceLink, buttons(handoff, search)),
      items,
      heading('资料包', '可编辑，不会自动传给模型。切换公司会保留已加入的来源。'),
      field('来源与内容', material),
      field('目标与偏好', needs),
      ai(
        kind,
        () => {
          if (!needs.value.trim() || (jobs && !material.value.trim()))
            throw Error('请补充目标条件，筛选岗位还需要来源材料。');
          return [
            '公司与岗位 · ' + company.value + ' ' + term.value,
            '目标与偏好 · ' + needs.value,
            '资料包',
            material.value || '未提供资料，仅给自拟计划，说明缺口。',
          ].join('\n');
        },
        jobs ? '合并去重并筛选' : '定制面试计划',
      ),
    );
  }
  async function open(kind, companies = false) {
    if (pending) return;
    window.pauseInterviewVoice?.();
    tab = kind;
    $('toolsTitle').textContent = titles[kind];
    body.replaceChildren();
    notice();
    $('practice').hidden = $('steps').hidden = true;
    panel.hidden = $('toolsClose').hidden = false;
    history.replaceState(null, '', '#' + (companies ? 'companies' : kind));
    for (const key of Object.keys(titles)) {
      if (key === kind) $(key).setAttribute('aria-current', 'page');
      else $(key).removeAttribute('aria-current');
    }
    if (narrow.matches) sidebar(false);
    window.scrollTo(0, 0);
    await operate(async () => {
      if (kind === 'profile')
        await profilePanel({
          body,
          notice,
          action,
          field,
          select,
          input,
          buttons,
          pair,
          list,
          heading,
          ai,
          copy,
          prefix,
        });
      else if (kind === 'apply')
        await applicationPanel({
          operate,
          snippets: () => profilePicker({ action, select, list, buttons, copy, notice }),
          body,
          notice,
          action,
          link,
          input,
          field,
          select,
          pair,
          buttons,
          heading,
          list,
        });
      else if (kind === 'boss') boss(await list('board'));
      else if (kind === 'accounts') (companies ? findCompanies : accounts)(await list('accounts'));
      else {
        portals = (await list('accounts')).portals;
        if (!lib) await library();
        discovery(kind);
      }
    });
  }
  for (const key of Object.keys(titles)) $(key).onclick = () => {
    if (tab !== key || !body.childElementCount) return open(key);
    if (narrow.matches) sidebar(false);
  };
  function returnToPractice() {
    if (tab) $(tab).removeAttribute('aria-current');
    tab = '';
    panel.hidden = $('toolsClose').hidden = true;
    $('practice').hidden = $('steps').hidden = false;
    history.replaceState(null, '', current ? '#' + current.id : location.pathname);
    body.replaceChildren();
    window.scrollTo(0, 0);
  }
  $('toolsClose').onclick = returnToPractice;
  $('side').addEventListener('click', (e) => {
    if (!e.target.closest('#history button, #new')) return;
    if (tab) returnToPractice();
    if (narrow.matches) sidebar(false);
  }, true);
  function fromHash() {
    const initial = location.hash.slice(1);
    if (initial === 'companies') open('accounts', true);
    else if (Object.hasOwn(titles, initial)) open(initial);
  }
  window.addEventListener('hashchange', fromHash);
  careerReady.then(fromHash);
})();
