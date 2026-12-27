'use strict';

function profilePicker({ action, select, list, buttons, copy, notice }, target) {
  const host = box('profile-picker');
  const start = action('从资料库选取', async () => {
    const { rows } = await list('profile');
    const usable = rows.filter((r) => !r.stale && r.group !== '待补充');
    if (!usable.length) throw Error('请先在求职资料库新增或核对资料。');
    const choice = select(
      '选择常用资料',
      usable.map((r) => r.group + ' · ' + r.title),
    );
    const preview = el('p', usable[0].text);
    choice.onchange = () => {
      preview.textContent = usable[choice.selectedIndex].text;
    };
    const use = action(
      target ? '加入简历要点' : '复制本条',
      async () => {
        const item = usable[choice.selectedIndex];
        const latest = (await list('profile')).rows.find((r) => r.id === item.id);
        if (!latest || latest.stale || latest.revision !== item.revision)
          throw Error('资料已更新，请重新选取。');
        if (!target) return copy(latest.text);
        const text = [target.value.trim(), latest.text].filter(Boolean).join('\n');
        if (text.length > target.maxLength) throw Error('加入后将超出字数，请先精简。');
        target.value = text;
        host.replaceChildren(start);
        notice('已加入简历要点。内容仍在本机。', true);
      },
      'primary',
    );
    host.replaceChildren(
      buttons(
        choice,
        use,
        action('收起', () => host.replaceChildren(start)),
      ),
      preview,
    );
  });
  host.append(start);
  return host;
}

async function profilePanel({
  body,
  dialog,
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
}) {
  let data = await list('profile');
  const group = select('资料分类', ['全部分类', ...data.groups]);
  const search = input('搜索资料', '搜索岗位、项目、技能…', 90);
  const max = input('字数上限', '不限字数', 4);
  max.type = 'number';
  max.min = '1';
  max.max = '4000';
  const count = el('small'),
    cards = box('profile-cards');
  function render() {
    const term = search.value.trim().toLowerCase();
    const matched = data.rows.filter(
      (r) =>
        (!group.selectedIndex || r.group === group.value) &&
        (!max.value || Array.from(r.text).length <= Number(max.value)) &&
        [r.title, r.group, r.text].join(' ').toLowerCase().includes(term),
    );
    count.textContent = '显示 ' + matched.length + ' / ' + data.rows.length + ' 条';
    cards.replaceChildren();
    if (!matched.length)
      cards.append(
        heading(
          data.rows.length ? '没有匹配项' : '还没有资料',
          data.rows.length
            ? '请调整分类、关键词或字数上限。'
            : '点击「新增资料」，或使用 $career-profile 按简历和项目资料整理。',
        ),
      );
    for (const r of matched) {
      const num = Array.from(r.text).length;
      const note = el('details');
      note.append(el('summary', '资料依据'), el('p', r.source + ' · ' + r.updated + ' 更新'));
      const tools = buttons(
        action('编辑', () => editor(r)),
        action('移除', async () => {
          if (
            await confirmView(
              '移除此条资料？',
              '不影响投递简历、账号和其他条目。',
              el('p', r.title),
              '确认移除',
            )
          ) {
            data = await list('profile', { op: 'remove', ...prefix(r), confirmed: true });
            render();
            notice('已移除。', true);
          }
        }),
      );
      if (!r.stale && r.group !== '待补充') {
        tools.prepend(
          action(
            '复制正文',
            async () => {
              const latest = (await list('profile')).rows.find((v) => v.id === r.id);
              if (!latest || latest.stale || latest.revision !== r.revision)
                throw Error('资料已变化，请重新打开资料库。');
              await copy(r.text);
            },
            'primary',
          ),
          action('按岗位改写', () => rewrite(r)),
        );
      }
      const card = box(
        'apply-card profile-card',
        box('row', el('small', r.group), el('small', num + ' 字')),
        el('h3', r.title),
      );
      if (r.stale) card.append(el('b', '投递简历有变更，请核对正文和依据后重新保存。', 'profile-warn'));
      card.append(el('p', r.text), note, tools);
      cards.append(card);
    }
  }
  function show() {
    body.replaceChildren(
      box(
        'row',
        heading('常用求职资料', '保存在本机。复制只包含正文，字数包含标点、空格与换行。'),
        action('＋ 新增资料', () => editor(), 'solid'),
      ),
      box('profile-search', group, search, max),
      count,
      cards,
    );
    render();
    dialog.scrollTop = 0;
  }
  function editor(r) {
    const category = select('所属分类', data.groups),
      name = input('资料标题', '例如 后端实习 · 精简版', 80),
      content = input('资料正文', '填入可复用的文字', 4000, true),
      source = input('资料依据', '例如 本人确认、简历或项目文档', 220);
    category.value = r?.group || (group.selectedIndex ? group.value : data.groups[0]);
    name.value = r?.title || '';
    content.value = r?.text || '';
    source.value = r?.source || '本人填写';
    content.rows = 8;
    const size = el('small');
    content.oninput = () => (size.textContent = Array.from(content.value.trim()).length + ' 字');
    content.oninput();
    body.replaceChildren(
      heading(r ? '编辑资料' : '新增资料', '请核实内容及来源。不要保存密码、证件号、验证码或患者资料。'),
      pair(field('分类', category), field('标题', name)),
      field('正文', content),
      size,
      field('依据', source),
      buttons(
        action('返回资料库', show),
        action(
          '保存资料',
          async () => {
            if (!name.value.trim() || !content.value.trim() || !source.value.trim())
              throw Error('请填写标题、正文和依据。');
            data = await list('profile', {
              op: 'save',
              ...prefix(r),
              baseline: data.baseline,
              group: category.value,
              title: name.value,
              text: content.value,
              source: source.value,
            });
            search.value = '';
            max.value = '';
            group.value = category.value;
            show();
            notice('已保存到本机。', true);
          },
          'solid',
        ),
      ),
    );
    dialog.scrollTop = 0;
  }
  function rewrite(r) {
    const text = input('选中资料', '核对后再发送', 4000, true),
      needs = input('岗位和改写要求', '填写岗位要求、用途与字数上限', 4000, true);
    text.value = r.text;
    if (max.value) needs.value = '不超过 ' + max.value + ' 字。';
    body.replaceChildren(
      heading('按岗位改写', '仅使用本条可编辑正文与下方要求。发送前可预览，结果不会覆盖原文。'),
      field('原文', text),
      field('岗位与要求', needs),
      action('返回资料库', show),
      ai(
        'profile',
        () => {
          if (!text.value.trim() || !needs.value.trim()) throw Error('请填写原文、岗位和改写要求。');
          return (
            '请根据下列事实改写，保留分工和数据口径，按要求控制字数。只给可粘贴的成稿。\n已核实材料\n' +
            text.value.trim() +
            '\n岗位和要求\n' +
            needs.value.trim()
          );
        },
        '预览改写请求',
      ),
    );
    dialog.scrollTop = 0;
  }
  search.oninput = max.oninput = group.onchange = () => {
    render();
    dialog.scrollTop = 0;
  };
  show();
}
