# Visible controls of one job page. No keyboard, clipboard, cookies or hidden API calls.
function Get-BossPart($document, $pattern) {
    $document.FindAll($tree, [System.Windows.Automation.Condition]::TrueCondition) |
        Where-Object { $_.Current.ClassName -match $pattern -and !$_.Current.IsOffscreen }
}
function Get-BossLines($document, $part) {
    $text = $null
    if (!$document.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern,[ref]$text)) {throw 'text'}
    $text.RangeFromChild($part).GetText(4000) -split '[\r\n]+' |
        ForEach-Object { $_.Trim() -replace '^•\s+', '' } | Where-Object { $_ }
}
function Get-BossButton($document, $label) {
    $buttons = @((Find-BossControls $document $types::Button)) + @((Find-BossControls $document $types::Hyperlink))
    $buttons | Where-Object { !$_.Current.IsOffscreen -and $_.Current.IsEnabled -and $_.Current.Name.Trim() -ceq $label }
}
function Invoke-BossButton($button) {
    if (@($button).Count -ne 1) {throw 'button'}
    $button[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}
function Assert-BossIdentity($document, $req, $path) {
    if ($root.Current.ProcessId -ne $BrowserId -or (Get-BossAddress $document) -cne $path) {throw 'page'}
    $menu = @(Find-BossControls $document $types::ListItem | Where-Object { $_.Current.ClassName -match '\bnav-figure\b' })
    if ($menu.Count -ne 1 -or $menu[0].Current.Name.Trim() -cne $req.user) {throw 'account'}
}
function Assert-BossChat($document, $req) {
    Assert-BossIdentity $document $req '/web/geek/chat'
    $headers = @(Get-BossPart $document '\b(chat-position|chat-header|chat-info)\b')
    if ($headers.Count -ne 1) {throw 'recipient'}
    $lines = @(Get-BossLines $document $headers[0])
    foreach ($name in @($req.company,$req.title,$req.recruiter)) {
        if (!$name -or $lines -cnotcontains $name) {throw 'target'}
    }
}
function Get-BossIncoming($document) {
    $messages = @(Get-BossPart $document '\bmessage-item\b')
    if (!$messages.Count -or $messages[-1].Current.ClassName -notmatch '\b(item-friend|item-other|other|is-friend)\b') {return ''}
    return (@(Get-BossLines $document $messages[-1]) -join [char]10)
}
function Get-BossJobHeader($document, $req) {
    # Edge often flattens the heading and company into Text and Hyperlink controls.
    # Only accept the primary job header before the description, never similar jobs.
    $controls = @($document.FindAll($tree, [System.Windows.Automation.Condition]::TrueCondition))
    $primary = $null
    $company = $false
    $actions = @()
    $description = -1
    for ($i=0; $i -lt $controls.Count; $i++) {
        $v = $controls[$i].Current
        if ($v.Name -match '^(职位描述|职位详情)$') {$description=$i;break}
        if ($v.Name -match '^(相似职位|推荐职位|看过该职位的人还看了)$') {break}
        if ($v.ClassName -match '\binfo-primary\b') {
            if ($primary) {throw 'job'}
            $primary = $controls[$i]
        }
        if (!$primary) {continue}
        if ($v.ClassName -match '\bbtn-startchat\b' -and $v.Name.Trim() -match '^(立即沟通|继续沟通)$' -and
            $v.ControlType -in @($types::Hyperlink, $types::Button)) {
            $actions += $controls[$i]
        }
        if ($v.ControlType -eq $types::Hyperlink -and $v.Name.Trim() -ceq $req.company -and
            $controls[$i].GetCurrentPropertyValue($value) -cmatch '^https://www\.zhipin\.com/gongsi/[a-zA-Z0-9_-]+') {
            $company=$true
        }
    }
    if (!$primary) {return}
    $title = @(Find-BossControls $primary $types::Text | Where-Object {$_.Current.Name.Trim() -ceq $req.title})
    if ($title.Count -ne 1) {throw 'job'}
    if (!$company) {throw 'company'}
    # Scrolling can add a sticky copy outside info-primary. Never use that copy.
    $main = @($primary.FindAll($tree,[System.Windows.Automation.Condition]::TrueCondition) |
        Where-Object {$_.Current.ClassName -match '\bbtn-startchat\b'})
    if ($main.Count -ne 1 -or !$main[0].Current.IsEnabled -or $actions -notcontains $main[0] -or
        @($actions | Where-Object {$_.Current.Name.Trim() -cne $main[0].Current.Name.Trim()}).Count) {throw 'entry'}
    return @{controls=$controls;description=$description;button=$main[0]}
}
function Show-BossPart($part) {
    if (!$part.Current.IsOffscreen) {return}
    $scroll = $null
    if (!$part.TryGetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern,[ref]$scroll)) {throw 'scroll'}
    for ($attempt=0; $attempt -lt 3; $attempt++) {
        $scroll.ScrollIntoView()
        for ($step=0; $step -lt 5; $step++) {
            Start-Sleep -Milliseconds 160
            if (!$part.Current.IsOffscreen) {return}
        }
    }
    throw 'scroll'
}
function Get-BossJobPerson($header, $req) {
    # Use the recruiter block in this job's description only. The following
    # company line must agree with the selected employer.
    $nodes = $header.controls
    if ($header.description -lt 0) {throw 'recipient'}
    $people = @()
    for ($i=$header.description+1; $i -lt $nodes.Count; $i++) {
        $v=$nodes[$i].Current
        if ($v.Name -match '^(公司介绍|工作地址|相似职位|推荐职位|公司信息)$') {break}
        if ($v.ClassName -cne 'name' -or $v.ControlType -ne $types::Text) {continue}
        if ($i+1 -ge $nodes.Count -or $nodes[$i+1].Current.Name.Trim() -cne $req.company) {continue}
        $people += $nodes[$i]
    }
    if ($people.Count -ne 1) {throw 'recipient'}
    $part=$people[0]
    Show-BossPart $part
    $name = $part.Current.Name.Trim() -replace '\s+(在线|刚刚活跃|今日活跃|昨日活跃|本周活跃|本月活跃|近[一二三两\d]+[天周月]活跃|\d+(分钟|小时|天|周|个月)(前|内)活跃)$',''
    if ($name -match '活跃|在线|[\r\n]') {throw 'recipient'}
    return $name
}
function Get-BossInline($document, $req) {
    Assert-BossIdentity $document $req ('/job_detail/' + $req.id + '.html')
    $header = Get-BossJobHeader $document $req
    if (!$header -or $header.button.Current.Name.Trim() -cne '继续沟通') {throw 'entry'}
    $panels = @(Get-BossPart $document '\bjob-body-wrapper\b' | Where-Object {$_.Current.ClassName -match '\bdialog-open\b'})
    if ($panels.Count -ne 1) {throw 'dialog'}
    # Edge flattens this popup into siblings of the job description.
    $parts = @($panels[0].FindAll([System.Windows.Automation.TreeScope]::Children,[System.Windows.Automation.Condition]::TrueCondition))
    $lists = @($parts | Where-Object {$_.Current.ClassName -ceq 'message-list'})
    if ($lists.Count -ne 1 -or $lists[0].Current.ControlType -ne $types::List) {throw 'messages'}
    $i = [array]::IndexOf($parts,$lists[0])
    if ($i -lt 2 -or $i+2 -ge $parts.Count) {throw 'dialog'}
    $title = $parts[$i-2].Current
    $inputBox = $parts[$i+1]
    $send = $parts[$i+2]
    if (!$req.recruiter -or !$req.company -or $title.ClassName -cne 'title' -or
        $title.Name.Trim() -cne ($req.recruiter + ' ' + $req.company + '·招聘者') -or
        $parts[$i-1].Current.ClassName -cne 'close') {throw 'recipient'}
    if ($title.IsOffscreen -or $lists[0].Current.IsOffscreen -or $inputBox.Current.IsOffscreen -or
        $inputBox.Current.ClassName -cne 'input-area' -or $inputBox.Current.ControlType -ne $types::Edit -or
        $inputBox.Current.IsPassword -or !$inputBox.Current.IsEnabled -or $send.Current.IsOffscreen -or
        $send.Current.ClassName -cnotmatch '^send-message( disable)?$' -or
        @(Find-BossControls $send $types::Text | Where-Object {$_.Current.Name -ceq '发送' -and !$_.Current.IsOffscreen}).Count -ne 1) {throw 'editor'}
    $editor = $inputBox.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
    if ($editor.Current.IsReadOnly) {throw 'draft'}
    return @{list=$lists[0];editor=$editor;send=$send}
}
function Assert-BossEmpty($document, $list) {
    # An empty accessible list is represented by a single object placeholder.
    $lines = @(Get-BossLines $document $list)
    if ($list.FindFirst($tree,[System.Windows.Automation.Condition]::TrueCondition) -or
        ($lines.Count -and ($lines.Count -ne 1 -or $lines[0] -cne [string][char]0xfffc))) {throw 'prior'}
}
function Send-BossInline($document, $req) {
    if ($req.kind -cne 'hello' -or !$req.text) {throw 'action'}
    $popup = Get-BossInline $document $req
    Assert-BossEmpty $document $popup.list
    if ($popup.editor.Current.Value) {throw 'draft'}
    Start-Sleep -Milliseconds 1300
    $ready = Get-BossInline $document $req
    if (!$ready.list.Equals($popup.list) -or $ready.editor.Current.Value) {throw 'draft'}
    Assert-BossEmpty $document $ready.list
    $ready.editor.SetValue($req.text)
    Start-Sleep -Milliseconds 350
    $ready = Get-BossInline $document $req
    if (!$ready.list.Equals($popup.list) -or !$ready.send.Equals($popup.send) -or $ready.editor.Current.Value -cne $req.text -or
        $ready.send.Current.ClassName -cne 'send-message' -or !$ready.send.Current.IsEnabled) {throw 'draft'}
    Assert-BossEmpty $document $ready.list
    Invoke-BossButton @($ready.send)
    Start-Sleep -Milliseconds 1800
    $after = Get-BossInline $document $req
    $out = @(Get-BossPart $after.list '\b(item-myself|is-me|myself)\b')
    if (!$after.list.Equals($popup.list) -or $after.editor.Current.Value -or $out.Count -ne 1 -or
        @(Find-BossControls $after.list $types::ListItem).Count -ne 1 -or
        @(Get-BossLines $document $out[0]) -cnotcontains $req.text -or
        @(Get-BossPart $after.list 'fail|error|sending').Count) {throw 'receipt'}
}
function Read-BossContact($req, $document, $user) {
    $path = '/job_detail/' + $req.id + '.html'
    Assert-BossIdentity $document $req $path
    $header = Get-BossJobHeader $document $req
    if ($header) {
        $continuing = @($header.button | Where-Object {$_.Current.Name.Trim() -ceq '继续沟通'})
    } else {
        $roles = @(Get-BossPart $document '\b(job-banner|job-primary|job-title)\b')
        $companies = @(Get-BossPart $document '\b(company-info|company-name|sider-company)\b')
        $titles = @($roles | ForEach-Object { Get-BossLines $document $_ })
        $names = @($companies | ForEach-Object { Get-BossLines $document $_ })
        if ($titles -cnotcontains $req.title) {throw 'job'}
        if ($names -cnotcontains $req.company) {throw 'company'}
        $continuing = @(Get-BossButton $document '继续沟通')
    }
    if ($Mode -eq 'inspect' -and $continuing.Count) {Write-BossEvent @{user=$user;contacted=$true};return}
    if ($header) {
        $person = Get-BossJobPerson $header $req
    } else {
        $people = @(Get-BossPart $document '\b(job-boss-name|boss-name)\b')
        if (!$people.Count) {$people = @(Get-BossPart $document '\bjob-boss-info\b')}
        if ($people.Count -ne 1) {throw 'recipient'}
        $person = @(Get-BossLines $document $people[0])[0]
    }
    Assert-BossIdentity $document $req $path
    if (!$person -or $person.Length -gt 50) {throw 'recipient'}
    if ($Mode -eq 'inspect') {Write-BossEvent @{user=$user;recruiter=$person};return}
    if ($Mode -ne 'contact' -or $person -cne $req.recruiter -or
        $req.kind -notin @('hello','refresh','reply','resume')) {throw 'action'}
    if ($req.kind -eq 'hello') {
        if ($continuing.Count) {throw 'contacted'}
        $button = @(Get-BossButton $document '立即沟通')
    } else {$button = $continuing}
    if ($header) {
        Show-BossPart $header.button
        $expected = if ($req.kind -eq 'hello') {'立即沟通'} else {'继续沟通'}
        if ($header.button.Current.IsOffscreen -or $header.button.Current.Name.Trim() -cne $expected) {throw 'entry'}
        $button=@($header.button)
    }
    Assert-BossIdentity $document $req $path
    Invoke-BossButton $button
    for ($i=0; $i -lt 25; $i++) {
        Start-Sleep -Milliseconds 300
        $chat = Find-BossControls $root $types::Document | Where-Object {!$_.Current.IsOffscreen} | Select-Object -First 1
        if ($chat -and $req.kind -eq 'hello' -and (Get-BossAddress $chat) -ceq $path -and
            @(Get-BossPart $chat '^message-list$').Count) {
            Send-BossInline $chat $req
            Write-BossEvent @{user=$user;delivered=$true}
            return
        }
        if ($chat -and (Get-BossAddress $chat) -ceq '/web/geek/chat') {
            try {Assert-BossChat $chat $req; break} catch {continue}
        }
    }
    Assert-BossChat $chat $req
    if ($req.kind -eq 'refresh') {Write-BossEvent @{user=$user;incoming=(Get-BossIncoming $chat)};return}
    if (!$req.text) {throw 'text'}
    if ($req.kind -eq 'resume') {
        $files = @(Get-BossPart $chat '\b(resume-current|resume-card selected|resume-item active)\b')
        if ($files.Count -ne 1 -or @(Get-BossLines $chat $files[0]) -cnotcontains $req.text) {throw 'file'}
        if (@(Find-BossControls $chat $types::Text | Where-Object {$_.Current.Name -eq '简历发送成功'}).Count) {throw 'receipt'}
        Assert-BossChat $chat $req
        Invoke-BossButton @(Get-BossButton $chat '发送简历')
        Start-Sleep -Milliseconds 800
        $dialogs = @(Get-BossPart $chat '\b(dialog|modal)\b')
        if ($dialogs.Count -eq 1 -and @(Get-BossLines $chat $dialogs[0]) -ccontains $req.text) {
            Assert-BossChat $chat $req
            Invoke-BossButton @(Get-BossButton $dialogs[0] '确认发送')
        }
        Start-Sleep -Milliseconds 1000
        Assert-BossChat $chat $req
        if (!@(Find-BossControls $chat $types::Text | Where-Object {$_.Current.Name -eq '简历发送成功' -and !$_.Current.IsOffscreen}).Count) {throw 'receipt'}
    } else {
        $out = '\b(item-myself|is-me|myself)\b'
        $before = @(Get-BossPart $chat $out).Count
        if ($req.kind -eq 'hello' -and ($before -or @(Get-BossPart $chat '\bmessage-item\b').Count)) {throw 'prior'}
        if ($req.kind -eq 'reply' -and (!$req.incoming -or (Get-BossIncoming $chat) -cne $req.incoming)) {throw 'stale'}
        $editors = @(Find-BossControls $chat $types::Edit | Where-Object {
            !$_.Current.IsPassword -and !$_.Current.IsOffscreen -and
            ($_.Current.AutomationId -eq 'chat-input' -or $_.Current.ClassName -match '\b(chat-editor|chat-input)\b')
        })
        if ($editors.Count -ne 1) {throw 'editor'}
        $editor = $editors[0].GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        if ($editor.Current.IsReadOnly -or $editor.Current.Value) {throw 'draft'}
        Assert-BossChat $chat $req
        $editor.SetValue($req.text)
        if ($editor.Current.Value -cne $req.text -or @(Get-BossPart $chat $out).Count -ne $before) {throw 'draft'}
        if ($req.kind -eq 'reply' -and (Get-BossIncoming $chat) -cne $req.incoming) {throw 'stale'}
        Assert-BossChat $chat $req
        Invoke-BossButton @(Get-BossButton $chat '发送')
        Start-Sleep -Milliseconds 1400
        Assert-BossChat $chat $req
        $after = @(Get-BossPart $chat $out)
        if ($after.Count -ne ($before+1) -or @(Get-BossLines $chat $after[-1]) -cnotcontains $req.text -or
            $after[-1].Current.ClassName -match '\b(fail|error|sending)\b' -or
            @(Get-BossPart $after[-1] '\b(fail|error|sending)\b').Count) {throw 'receipt'}
    }
    Write-BossEvent @{user=$user;delivered=$true}
}
