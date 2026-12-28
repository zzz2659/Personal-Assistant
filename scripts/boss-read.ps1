# Inspect one dedicated Edge window. Only a separate confirmed request can contact a recipient.
param(
    [Parameter(Mandatory=$true)][int]$BrowserId,
    [Parameter(Mandatory=$true)][long]$WindowHandle,
    [ValidateSet('login','scan','scheduled','inspect','contact','locate')][string]$Mode
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$element = [System.Windows.Automation.AutomationElement]
$types = [System.Windows.Automation.ControlType]
$tree = [System.Windows.Automation.TreeScope]::Descendants
$value = [System.Windows.Automation.ValuePattern]::ValueProperty

function Write-BossEvent($eventData) {
    [Console]::WriteLine(($eventData | ConvertTo-Json -Compress -Depth 5))
}
function Find-BossControls($parent, $kind) {
    $condition = [System.Windows.Automation.PropertyCondition]::new($element::ControlTypeProperty,$kind)
    $parent.FindAll($tree,$condition)
}
function Get-BossAddress($document) {
    $address = [uri]$document.GetCurrentPropertyValue($value)
    if ($address.Scheme -eq 'https' -and $address.IsDefaultPort -and $address.Host -eq 'www.zhipin.com') {
        return $address.AbsolutePath
    }
    return ''
}
function Read-BossCards($doc, $items) {
    $text = $null
    $hasText = $doc.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern,[ref]$text)
    foreach ($item in $items) {
        if ($item.Current.ClassName -notmatch '\bjob-card-(box|wrapper)\b') {continue}
        $job = $null
        $company = $null
        foreach ($link in (Find-BossControls $item $types::Hyperlink)) {
            $url = $link.GetCurrentPropertyValue($value)
            if ($url -cmatch '^https://www\.zhipin\.com/job_detail/([a-zA-Z0-9_-]{5,100})\.html(?:[?#]|$)') {
                $job = @{id=$Matches[1];title=$link.Current.Name}
            } elseif ($url -cmatch '^https://www\.zhipin\.com/gongsi/') {
                $company = $link.Current.Name
            }
        }
        if (!$job -or !$company) {continue}
        $job.company = $company
        $job.body = $item.Current.Name
        if ($hasText) {
            try { $job.body = $text.RangeFromChild($item).GetText(1600) } catch {}
        }
        $job
    }
}

$watch = [Diagnostics.Stopwatch]::StartNew()
if ($Mode -in @('inspect','contact')) {
    . (Join-Path $PSScriptRoot 'boss-contact.ps1')
    $request = [Console]::In.ReadToEnd() | ConvertFrom-Json
}
$browser = Get-Process -Id $BrowserId -ErrorAction SilentlyContinue
if (!$browser -or $browser.ProcessName -ne 'msedge') {Write-BossEvent @{error='applyedge'}; exit}
$root = $element::FromHandle([IntPtr]$WindowHandle)
if (!$root -or $root.Current.ProcessId -ne $BrowserId) {Write-BossEvent @{error='applyedge'}; exit}
if ($Mode -eq 'locate') {
    $request = [Console]::In.ReadToEnd() | ConvertFrom-Json
    $front = Find-BossControls $root $types::Document | Where-Object { !$_.Current.IsOffscreen } | Select-Object -First 1
    $matched = $front -and @(Find-BossControls $root $types::TabItem).Count -eq 1 -and
        (Get-BossAddress $front) -ceq ('/job_detail/' + $request.id + '.html')
    Write-BossEvent @{matched=[bool]$matched}
    return
}
$doc = $null
$waiting = $false
$prompted = $false
$started = 0
$problem = 'boss_page'
$verified = ''
$lastCount = 0
$scrolls = 0
$nextCheck = 0
$lastCheck = ''
$checkCount = 0
try {
    while ($watch.Elapsed.TotalSeconds -lt 200) {
        Start-Sleep -Milliseconds 500
        $browser.Refresh()
        if ($browser.HasExited) {
            $problem = if ($root) {'boss_cancelled'} else {'applyedge'}
            break
        }
        if ($WindowHandle -ne $root.Current.NativeWindowHandle -or
            @(Find-BossControls $root $types::TabItem).Count -gt 1) {
            $problem='applyedge'
            break
        }
        $elapsed = $watch.Elapsed.TotalSeconds
        if (!$waiting -and $elapsed - $started -gt 22) {break}
        try {
            $doc = Find-BossControls $root $types::Document | Where-Object { !$_.Current.IsOffscreen } | Select-Object -First 1
            if (!$doc) {continue}
            $path = Get-BossAddress $doc
            if (!$path) {continue}
            # Never reload a verification page. Stop on repeated challenges.
            $uri = [uri]$doc.GetCurrentPropertyValue($value)
            if ($path -match 'verify|captcha|security' -or $uri.Query -match '[?&]_security_check=') {
                if ($lastCheck -cne $uri.AbsoluteUri) {
                    $lastCheck = $uri.AbsoluteUri
                    $checkCount++
                }
                if ($checkCount -ge 4) {$problem='boss_verification'; break}
            }
            $items = @(Find-BossControls $doc $types::ListItem)
            $accounts = @($items | Where-Object { $_.Current.ClassName -match '\bnav-figure\b' })
            $name = ''
            if ($accounts.Count -eq 1) {
                $name = $accounts[0].Current.Name.Trim()
                if ($name -match '登录|注册|验证码|[\r\n]' -or $name.Length -gt 50) {$name=''}
            }
            $prompt = $path -match '/web/user/|verify|captcha|security'
            $empty = $false
            foreach ($label in (Find-BossControls $doc $types::Text)) {
                if ($label.Current.IsOffscreen) {continue}
                if ($label.Current.Name -match '请完成安全验证|滑动验证|访问异常|操作过于频繁|安全校验|请完成验证|登录后继续') {$prompt=$true}
                if ($label.Current.Name -match '暂无相关职位|没有找到相关职位|暂无符合条件的职位') {$empty=$true}
            }
            # A slow header, a blank document or a changed selector is not a logout.
            if (!$prompt -and !$name -and $elapsed -ge 5) {
                foreach ($link in (Find-BossControls $doc $types::Hyperlink)) {
                    if (!$link.Current.IsOffscreen -and $link.Current.Name.Trim() -match '^(登录|登录\s*[/／]\s*注册|注册\s*[/／]\s*登录)$') {
                        $prompt = $true
                        break
                    }
                }
            }
            if ($prompt) {
                $problem='boss_login'
                if ($Mode -in @('scheduled','inspect','contact')) {break}
                if (!$waiting) {Write-BossEvent @{stage='waiting'}; $waiting=$true; $prompted=$true}
                continue
            }
            if (!$name) {continue}
            if ($waiting) {Write-BossEvent @{stage='resumed'}}
            if ($verified -and $name -cne $verified) { $problem='boss_account'; break }
            if (!$verified) {
                $verified = $name
                $started = $elapsed
                $problem = 'boss_page'
                $waiting = $false
                continue
            }
            $waiting = $false
            $address = [uri]$doc.GetCurrentPropertyValue($value)
            if ($Mode -in @('inspect','contact')) {
                if ($name -cne $request.user) {Write-BossEvent @{error='boss_account'}; return}
                try { Read-BossContact $request $doc $name }
                catch {
                    $reason = $_.Exception.Message
                    if ($Mode -eq 'inspect' -and $reason -in @('job','company','entry','scroll','recipient')) {
                        Write-BossEvent @{error=('boss_check_'+$reason)}
                    } else {Write-BossEvent @{error='boss_target'}}
                }
                return
            }
            if ($Mode -eq 'login' -or $path -ne '/web/geek/jobs' -or
                ($prompted -and $address.Query -notmatch '[?&]query=[^&]+')) {
                Write-BossEvent @{user=$name;redirected=$true;resumed=$prompted}
                return
            }
            $cards = @($items | Where-Object { $_.Current.ClassName -match '\bjob-card-(box|wrapper)\b' })
            if ($cards.Count -gt $lastCount -and $cards.Count -lt 60 -and $scrolls -lt 3) {
                $lastCount = $cards.Count
                $scroll = $null
                if ($cards[-1].TryGetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern,[ref]$scroll)) {
                    try {
                        $scroll.ScrollIntoView()
                        $scrolls++
                        $nextCheck = $elapsed + 1.8
                        continue
                    } catch [System.InvalidOperationException] {}
                }
            }
            if ($elapsed -lt $nextCheck) {continue}
            $rows = @(Read-BossCards $doc $items)
            if (!$rows.Count -and !$empty) {continue}
            if ((Get-BossAddress $doc) -ne $path -or
                [uri]$doc.GetCurrentPropertyValue($value) -ne $address) {continue}
            Write-BossEvent @{user=$name;cards=$rows}
            return
        } catch [System.Windows.Automation.ElementNotAvailableException] {
            continue
        }
    }
    Write-BossEvent @{error=$problem}
} catch [System.Windows.Automation.ElementNotAvailableException] {
    Write-BossEvent @{error='boss_cancelled'}
}
