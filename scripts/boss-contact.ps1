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
function Read-BossContact($req, $document, $user) {
    $path = '/job_detail/' + $req.id + '.html'
    Assert-BossIdentity $document $req $path
    $roles = @(Get-BossPart $document '\b(job-banner|job-primary|job-title)\b')
    $companies = @(Get-BossPart $document '\b(company-info|company-name|sider-company)\b')
    $titles = @($roles | ForEach-Object { Get-BossLines $document $_ })
    $names = @($companies | ForEach-Object { Get-BossLines $document $_ })
    if ($titles -cnotcontains $req.title -or $names -cnotcontains $req.company) {throw 'job'}
    $continuing = @(Get-BossButton $document '继续沟通')
    if ($Mode -eq 'inspect' -and $continuing.Count) {Write-BossEvent @{user=$user;contacted=$true};return}
    $people = @(Get-BossPart $document '\b(job-boss-name|boss-name)\b')
    if (!$people.Count) {$people = @(Get-BossPart $document '\bjob-boss-info\b')}
    if ($people.Count -ne 1) {throw 'recipient'}
    $person = @(Get-BossLines $document $people[0])[0]
    if (!$person -or $person.Length -gt 50) {throw 'recipient'}
    if ($Mode -eq 'inspect') {Write-BossEvent @{user=$user;recruiter=$person};return}
    if ($Mode -ne 'contact' -or $person -cne $req.recruiter -or
        $req.kind -notin @('hello','refresh','reply','resume')) {throw 'action'}
    if ($req.kind -eq 'hello') {
        if ($continuing.Count) {throw 'contacted'}
        $button = @(Get-BossButton $document '立即沟通')
    } else {$button = $continuing}
    Assert-BossIdentity $document $req $path
    Invoke-BossButton $button
    for ($i=0; $i -lt 25; $i++) {
        Start-Sleep -Milliseconds 300
        $chat = Find-BossControls $root $types::Document | Select-Object -First 1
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
