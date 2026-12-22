<#
Offline checks of inverter_dump.ps1: redaction, strict JSON, the SunSpec
walk, the Modbus wire and the login, on synthetic data. Exits 1 and names
each failed check.

    pwsh -NoProfile -File tools/inverter_dump.tests.ps1
#>
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'inverter_dump.ps1')

$script:Failures = New-Object System.Collections.Generic.List[string]
$script:Checks = 0

function Assert-True([bool]$Condition, [string]$Name) {
    $script:Checks++
    if (-not $Condition) { $script:Failures.Add($Name) }
}

function Test-ValidJson([string]$Text) {
    # An independent parser where there is one, so the tool does not vouch
    # for its own output.
    if ($PSVersionTable.PSVersion.Major -lt 6) { return Test-JsonText $Text }
    try {
        [System.Text.Json.JsonDocument]::Parse($Text).Dispose()
        return $true
    } catch {
        return $false
    }
}

function Protect-One([string]$Body, [string]$HostName = '') {
    return (ConvertTo-ExportBodies @($Body) $true $HostName)[0]
}

# -- the shapes that came out as invalid JSON ----------------------------------

$cases = [ordered]@{
    'a long id'            = @('{"boardId":1234567890123}', '1234567890123')
    'an exponent'          = @('{"secret":1e12}', '1e12')
    'nested arrays'        = @('{"dns":[["192.168.1.1"],["192.168.1.2"]],"other":true}', '192.168.1')
    'an object value'      = @('{"password":{"value":"synthetic-secret-value"}}', 'synthetic-secret-value')
    'a key beneath one'    = @('{"psk":{"synthetic-secret-key":true}}', 'synthetic-secret-key')
    'an escaped repeat'    = @('{"serialNumber":"SN-ABC-123","description":"SN-ABC-123"}', 'ABC')
    'a public address'     = @('{"dns":["8.8.8.8"],"note":"via 8.8.8.8"}', '8.8.8.8')
}
foreach ($name in $cases.Keys) {
    $body, $secret = $cases[$name]
    $out = Protect-One $body
    Assert-True (Test-ValidJson $out) "$name stays valid JSON: $out"
    Assert-True (-not $out.Contains($secret)) "$name is redacted: $out"
}
Assert-True ((Protect-One '{"dns":[["192.168.1.1"]],"other":true}').Contains('"other":true')) 'a value after a sensitive array survives'

# -- what JSON is, on both PowerShell versions -----------------------------------

# JSON numbers are ASCII digits only; .NET's \d also takes other scripts' digits.
$arabicOne = [string][char]0x0661
foreach ($foreignDigits in @("[1$arabicOne]", "[1e$arabicOne]")) {
    $out = Protect-One $foreignDigits
    Assert-True ($out.StartsWith('"')) "$foreignDigits is kept as a string"
    Assert-True (Test-ValidJson $out) "$foreignDigits as a string is valid JSON"
}

foreach ($notJson in @('{foo:1}', "{'foo':'bar'}", '{"a":01}', '[1,]', '{"a" "b"}', '"', 'True', '[-]', ('[1' + [char]0xA0 + ']'), '{"a":1}}', '')) {
    $out = Protect-One $notJson
    Assert-True ($out.StartsWith('"')) "$notJson is kept as a string"
    Assert-True (Test-ValidJson $out) "$notJson as a string is valid JSON"
}
$caseKeys = (ConvertTo-ExportBodies @('{"On":1,"on":2}') $false '')[0]
Assert-True ($caseKeys -ceq '{"On":1,"on":2}') "keys differing in case are both kept: $caseKeys"

# -- what is redacted, and what stays ----------------------------------------------

$bodies = ConvertTo-ExportBodies @(
    '{"text":"device ABCD1234 ok"}',
    '{"serial":"ABCD1234"}'
) $true ''
Assert-True (-not $bodies[0].Contains('ABCD1234')) "a value found in a later answer is redacted in an earlier one: $($bodies[0])"

$errorText = Protect-One 'No such host is known. (inverter.example:80)' 'inverter.example'
Assert-True (-not $errorText.Contains('inverter.example')) "the host in an error text is redacted: $errorText"

$upper = Protect-One 'No such host is known. (inverter.example:80)' 'INVERTER.EXAMPLE'
Assert-True (-not $upper.Contains('inverter.example')) "the host is redacted in another spelling: $upper"

$short = Protect-One '{"pv_power":1,"note":"host pv down"}' 'pv'
Assert-True ($short.Contains('"pv_power"')) "a short host does not cut field names: $short"
Assert-True (-not $short.Contains('host pv down')) "a short host is redacted as a word: $short"

$network = Protect-One '{"gateway":"192.168.250.1","ipAddress":"192.168.250.181","other":"192.168.250.10"}'
Assert-True (-not ($network -match '<redacted>\d')) "an address is not cut to a remainder: $network"
Assert-True (-not $network.Contains('192.168.250')) "every private address is redacted: $network"

$kept = Protect-One '{"commandsApi":"10.1.0","v":236.69966666666724,"tokenFormatVersion":"1","ssid":"","on":1,"at":"2026-09-28T21:08:09+00:00"}'
foreach ($value in @('"10.1.0"', '236.69966666666724', '"tokenFormatVersion":"1"', '"on":1', '21:08:09')) {
    Assert-True ($kept.Contains($value)) "$value is kept: $kept"
}

$short = (ConvertTo-ExportBodies @('{"zip":1}', '{"count":1,"name":"1 of 1"}') $true '')[1]
Assert-True ($short -ceq '{"count":1,"name":"1 of 1"}') "a short sensitive value does not take every match: $short"

# Words learned from a field description and from a sensitive
# object's settings were cut out of every answer, keys included.
$schema = ConvertTo-ExportBodies @(
    '{"psk":"synthetic-psk-value","_psk_meta":{"valueType":"String","displayType":"Password"}}',
    '{"channels":["COMBINER_STRING_01"],"valueType":"String","label":"Password"}'
) $true ''
Assert-True ($schema[0].Contains('"valueType":"String"')) "a field description is no secret: $($schema[0])"
Assert-True ($schema[1] -ceq '{"channels":["COMBINER_STRING_01"],"valueType":"String","label":"Password"}') "words of a field description stay elsewhere: $($schema[1])"
Assert-True (-not $schema[0].Contains('synthetic-psk-value')) "the secret beside its description is redacted: $($schema[0])"

$modes = ConvertTo-ExportBodies @(
    '{"ip":{"mode":"manual","hostname":"synthetic-host-name"}}',
    '{"BAT_M0_SOC_MODE":"manual","options":{"manual":1,"auto":2},"note":"synthetic-host-name"}'
) $true ''
Assert-True ($modes[1].StartsWith('{"BAT_M0_SOC_MODE":"manual","options":{"manual":1,"auto":2}')) "a mode word under a sensitive object stays elsewhere: $($modes[1])"
Assert-True (-not $modes[1].Contains('synthetic-host-name')) "a name under a sensitive object is still learned: $($modes[1])"

$device = Protect-One '{"hwrevisions":{"3PN10K-31000000000000017":"31000000000000017|4,071,594|0.6L__|"},"mac":"00:03:AC:12:34:56","commonName":"pilot-0.6e-3100000000000000019_1600000000"}'
foreach ($secret in @('31000000000000017', '12:34:56', '3100000000000000019')) {
    Assert-True (-not $device.Contains($secret)) "$secret is redacted: $device"
}
Assert-True ($device.Contains('4,071,594')) "a part number is kept: $device"

# Firmware 1.43.7-1 names the Wi-Fi access point; its address tells where it stands.
foreach ($accessPoint in @('02:00:5e:10:00:01', '02-00-5E-10-00-01', '02005e100001', '0200.5e10.0001')) {
    $out = Protect-One "{`"network`":{`"bssid`":`"$accessPoint`",`"signal_strength_dBm`":-60}}"
    Assert-True (-not $out.Contains($accessPoint)) "the access point $accessPoint is redacted: $out"
    Assert-True ($out.Contains('"signal_strength_dBm":-60')) "the signal strength is kept: $out"
}

$ipv6 = Protect-One '{"a":"2001:db8:85a3::8a2e:370:7334","b":"FE80::1","c":"2001:0db8:0000:0000:0000:ff00:0042:8329"}'
foreach ($secret in @('2001:db8', 'FE80', '0042:8329')) {
    Assert-True (-not $ipv6.Contains($secret)) "the IPv6 address $secret is redacted: $ipv6"
}

# A Datamanager names its serial UniqueIdentifier (GetLoggerInfo).
$logger = Protect-One '{"Body":{"LoggerInfo":{"UniqueIdentifier":"240.100013","ProductID":"fronius-datamanager-card"}}}'
Assert-True (-not $logger.Contains('240.100013')) "the Datamanager serial is redacted: $logger"
Assert-True ($logger.Contains('fronius-datamanager-card')) "the product beside it stays: $logger"

# The time zone's city says where the device is: a Datamanager names it in
# GetLoggerInfo, a GEN24 under timezone and timeZone.
$zone = Protect-One '{"a":{"TimezoneLocation":"Vienna","TimezoneName":"CET","UTCOffset":3600},"b":{"timezone":"Europe/Lisbon"},"c":{"timeZone":"Europe/Madrid"}}'
foreach ($city in @('Vienna', 'Lisbon', 'Madrid')) {
    Assert-True (-not $zone.Contains($city)) "the city $city is redacted: $zone"
}
Assert-True ($zone.Contains('CET') -and $zone.Contains('3600')) "the offset stays: $zone"
# UTC is no place, and redacting it would cut it out of every other text.
$utc = Protect-One '{"timezone":"UTC","text":"UTC offset"}'
Assert-True ($utc.Contains('UTC offset')) "a text with the zone's name stays readable: $utc"
$paris = Protect-One '{"TimezoneLocation":"Paris","path":"/config/views/comparison/"}'
Assert-True ($paris.Contains('/config/views/comparison/')) "a city inside another word stays: $paris"
Assert-True (-not $paris.Contains('"Paris"')) "the city itself is redacted: $paris"

$raw = (ConvertTo-ExportBodies @('{"serial":"ABCD1234"}') $false '')[0]
Assert-True ($raw.Contains('ABCD1234')) 'without redaction the serial is kept'

# -- the SunSpec walk --------------------------------------------------------------

function New-FakeUnit([int[]]$Common, [int[]]$Headers) {
    # Registers from 40000 on: marker, the common model, then what follows.
    $map = @{}
    $map[40000] = 0x5375
    $map[40001] = 0x6E53
    $map[40002] = 1
    $map[40003] = $Common.Length
    for ($i = 0; $i -lt $Common.Length; $i++) { $map[40004 + $i] = $Common[$i] }
    $next = 40004 + $Common.Length
    for ($i = 0; $i -lt $Headers.Length; $i++) { $map[$next + $i] = $Headers[$i] }
    return $map
}

$common = 1..65
$script:FakeRegisters = New-FakeUnit $common @()
$read = {
    param($Unit, $Address, $Count)
    if (-not $script:FakeRegisters.ContainsKey($Address)) { throw 'Modbus exception 2' }
    return , [int[]]@($Address..($Address + $Count - 1) | ForEach-Object { $script:FakeRegisters[$_] })
}
$refused = Read-SunSpecUnit $read 1 $true
Assert-True ($refused.models.Count -eq 1) 'a refused read past the last model keeps the models read'
Assert-True (-not $refused.complete -and $refused.error -like 'Modbus exception*') 'a refused read is no complete chain'
$registers = $refused.models[0].registers
Assert-True ((@($registers[48..63]) | Where-Object { $_ -ne 0 }).Count -eq 0) 'the serial registers are zeroed'
Assert-True ($registers[47] -eq 48 -and $registers[64] -eq 65) 'the registers beside the serial stay'

$script:FakeRegisters = New-FakeUnit $common @(0xFFFF, 0)
$complete = Read-SunSpecUnit $read 1 $false
Assert-True ($complete.complete -and -not $complete.error) 'the end marker completes the chain'
Assert-True ($complete.models[0].registers[50] -eq 51) 'without redaction the serial registers stay'

$long = 1..126
$script:FakeRegisters = New-FakeUnit $long @(0xFFFF, 0)
$split = Read-SunSpecUnit $read 1 $false
Assert-True ($split.models[0].registers.Count -eq 126 -and $split.models[0].registers[125] -eq 126) 'a model longer than one read is read whole'

$script:Answering = @{ 1 = (New-FakeUnit $common @(0xFFFF, 0)); 201 = (New-FakeUnit $common @(0xFFFF, 0)) }
$byUnit = {
    param($Unit, $Address, $Count)
    if (-not $script:Answering.ContainsKey($Unit)) { throw 'The connection closed.' }
    $map = $script:Answering[$Unit]
    return , [int[]]@($Address..($Address + $Count - 1) | ForEach-Object { $map[$_] })
}
$units = Read-ModbusUnits $byUnit @(1, 200, 201) $false 6>$null
Assert-True ($units['200'].error -and $units['201'].complete) 'an absent meter does not end the search'

$export = New-ExportText $null $true ([ordered]@{ port = 502; units = $units }) @('/a') @(200) @('{"zip":12345}')
Assert-True (Test-ValidJson $export) 'the whole export is valid JSON'
Assert-True ($export.Contains('[1,2,3,4,5')) 'register values are no text to redact'

# -- the Modbus wire -----------------------------------------

function New-FakeStream([byte[]]$Reply) {
    # What the tool writes is kept in Sent; its reads are served from Reply.
    $stream = [pscustomobject]@{
        Sent  = New-Object System.Collections.Generic.List[byte]
        Reply = New-Object System.IO.MemoryStream (, $Reply)
    }
    $stream | Add-Member ScriptMethod Write {
        param($Buffer, $Offset, $Count)
        $this.Sent.AddRange([byte[]]$Buffer[$Offset..($Offset + $Count - 1)])
    }
    $stream | Add-Member ScriptMethod Read {
        param($Buffer, $Offset, $Count)
        return $this.Reply.Read($Buffer, $Offset, $Count)
    }
    return $stream
}

function Get-ReadError($Stream) {
    try {
        $null = Read-Registers $Stream 1 40000 2
        return ''
    } catch {
        return $_.Exception.Message
    }
}

$script:TransactionId = 0x1233
$wire = New-FakeStream ([byte[]]@(0x12, 0x34, 0, 0, 0, 7, 1, 3, 4, 0x53, 0x75, 0x6E, 0x53))
$marker = Read-Registers $wire 1 40000 2
$request = $wire.Sent.ToArray() -join ','
# Transaction 0x1234, protocol 0, six bytes; unit 1, function 3, 40000, two registers.
Assert-True ($request -eq '18,52,0,0,0,6,1,3,156,64,0,2') "a read asks for holding registers and nothing else: $request"
Assert-True ($marker.Count -eq 2 -and $marker[0] -eq 0x5375 -and $marker[1] -eq 0x6E53) "the answer comes back as registers: $($marker -join ',')"

$refusal = Get-ReadError (New-FakeStream ([byte[]]@(0, 1, 0, 0, 0, 3, 1, 0x83, 2)))
Assert-True ($refusal -eq "$ModbusProtocolError 2") "an exception reply is reported as one: $refusal"
$cut = Get-ReadError (New-FakeStream ([byte[]]@(0, 1, 0, 0)))
Assert-True ($cut -eq 'The connection closed.') "a reply cut short ends the read: $cut"

# Only an exception reply keeps request and answer in step; after any other
# failure a late answer would pass for the next request's registers.
$script:Connects = 0
& {
    function Connect-Modbus { $script:Connects++ }
    function Read-Registers { throw 'The operation has timed out.' }
    $null = Read-Modbus $false 6>$null
}
Assert-True ($script:Connects -eq 1 + $LastModbusUnit) "a timeout reconnects before the next unit: $($script:Connects) connects"

$script:AskedUnits = New-Object System.Collections.Generic.List[int]
& {
    $AllUnits = $true
    function Connect-Modbus {}
    function Read-Registers($Stream, $Unit) {
        $script:AskedUnits.Add($Unit)
        throw "$ModbusProtocolError 11"
    }
    $null = Read-Modbus $false 6>$null
}
$expected = (1..247) -join ','
Assert-True (($script:AskedUnits -join ',') -eq $expected) "a meter on an unexpected unit is found with -AllUnits: $($script:AskedUnits.Count) units asked"

function Get-AskedUnits([bool]$Datamanager, [int[]]$Answering, [int]$FirstMeter = $FirstMeterUnit) {
    # The units asked for their SunSpec marker, in order; the units named answer a whole chain.
    $script:AskedUnits = New-Object System.Collections.Generic.List[int]
    $script:AnsweringUnits = $Answering
    & {
        $FirstMeterUnit = $FirstMeter
        function Connect-Modbus {}
        function Read-Registers($Stream, $Unit, $Address, $Count) {
            if ($Address -eq $SunSpecBase) { $script:AskedUnits.Add($Unit) }
            if ($script:AnsweringUnits -notcontains $Unit) { throw "$ModbusProtocolError 11" }
            $map = New-FakeUnit $common @(0xFFFF, 0)
            return , [int[]]@($Address..($Address + $Count - 1) | ForEach-Object { $map[$_] })
        }
        $script:ModbusRead = Read-Modbus $false $Datamanager 6>$null
    }
    return $script:AskedUnits -join ','
}
function Get-SortedAskedUnits { return (@($script:AskedUnits) | Sort-Object) -join ',' }

$asked = Get-AskedUnits $true @(1, 240)
$expected = (@(1) + @(200..209) + @(240)) -join ','
Assert-True ($asked -eq $expected) "a Datamanager's meter is looked for on unit 240 too: $asked"
$asked = Get-AskedUnits $false @(1, 200)
$expected = (@(1) + @(200..209)) -join ','
Assert-True ($asked -eq $expected) "an inverter with the GEN24 web interface is not asked unit 240: $asked"
$asked = Get-AskedUnits $true @(1, 240) 235
$expected = (@(1) + @(235..244)) -join ','
Assert-True ($asked -eq $expected) "a meter numbering that holds 240 asks it once: $asked"

$everyUnit = (1..247) -join ','
$asked = Get-AskedUnits $false @(1)
$usual = (@(1) + @(200..209)) -join ','
Assert-True ($asked.StartsWith("$usual,") -and (Get-SortedAskedUnits) -eq $everyUnit) "without a meter at the usual units every unit is asked, each once: $($script:AskedUnits.Count) units asked"
Assert-True ($script:ModbusRead.units.Count -eq 247) "the search of every unit keeps each unit's answer: $($script:ModbusRead.units.Count)"
$null = Get-AskedUnits $true @(1)
Assert-True ((Get-SortedAskedUnits) -eq $everyUnit) "a Datamanager without a meter at 240 asks every unit once: $($script:AskedUnits.Count) units asked"
$asked = Get-AskedUnits $false @(1, 57)
Assert-True ($script:ModbusRead.units['57'].complete -eq $true) "a meter outside the usual units is found without -AllUnits: $($script:AskedUnits.Count) units asked"

# The registers of a Datamanager outside SunSpec; a refused one leaves the others.
$asked = New-Object System.Collections.Generic.List[string]
$fronius = Read-FroniusRegisters {
    param($Unit, $Address, $Count)
    $asked.Add("${Unit}:${Address}+${Count}")
    if ($Address -eq 215) { throw "$ModbusProtocolError 2" }
    return , [int[]]@(1..$Count)
} 1
Assert-True (($asked -join ' ') -eq '1:213+1 1:215+2 1:499+14') "the Fronius registers asked: $asked"
Assert-True ($fronius['499'].registers.Count -eq 14 -and -not $fronius['499'].error) 'the site totals are kept'
Assert-True ($fronius['215'].error -and $fronius['213'].registers[0] -eq 1) 'a refused Fronius register does not end the read'
$null = Get-AskedUnits $true @(1, 240)
Assert-True ($script:ModbusRead.fronius['499'].registers.Count -eq 14) "a Datamanager's own registers are in the file"
$export = New-ExportText $null $true $script:ModbusRead @('/a') @(200) @('{}')
Assert-True ((Test-ValidJson $export) -and $export.Contains('"fronius"')) 'the file with them is valid JSON'
$null = Get-AskedUnits $false @(1, 200)
Assert-True (-not $script:ModbusRead.Contains('fronius')) 'an inverter with the GEN24 web interface is not asked for them'

$script:Connects = 0
& {
    function Connect-Modbus { $script:Connects++ }
    function Read-Registers { throw "$ModbusProtocolError 2" }
    $null = Read-Modbus $false 6>$null
}
Assert-True ($script:Connects -eq 1) "an exception reply keeps the connection: $($script:Connects) connects"

# -- the login -------------------------------------------------------------

$versions = '{"authenticationOptions":{"digest":{"customerHashingVersion":2,"technicianHashingVersion":1}}}'
Assert-True ((Get-SecretHasher $versions 'technician') -is [System.Security.Cryptography.MD5]) 'hashing version 1 logs in with MD5'
Assert-True ((Get-SecretHasher $versions 'customer') -is [System.Security.Cryptography.SHA256]) 'hashing version 2 logs in with SHA-256'
Assert-True ((Get-SecretHasher '{}' 'customer') -is [System.Security.Cryptography.SHA256]) 'no hashing version logs in with SHA-256'

function Get-TestHex($Hasher, [string]$Text) {
    # Independent of the tool's Get-Hex, so the tool does not vouch for itself.
    return [BitConverter]::ToString($Hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($Text))).Replace('-', '').ToLower()
}

$script:Role = 'technician'
$script:Password = 'synthetic-password'
$script:Requests = New-Object System.Collections.Generic.List[object]
& {
    function Send-Get([string]$Path, [string]$Authorization) {
        $script:Requests.Add(@($Path, $Authorization))
        $response = New-Object System.Net.Http.HttpResponseMessage ([System.Net.HttpStatusCode]::OK)
        if (-not $Authorization) {
            $response.StatusCode = [System.Net.HttpStatusCode]::Unauthorized
            [void]$response.Headers.TryAddWithoutValidation('X-WWW-Authenticate', 'Digest realm="synthetic-realm", nonce="synthetic-nonce", qop="auth"')
        }
        $response.Content = New-Object System.Net.Http.StringContent ''
        return $response
    }
    # The answer of /api/status/common decides the hashing.
    $script:LoginStatus = Invoke-Login @{ status = 200; body = $versions }
}
$header = [string]$script:Requests[$script:Requests.Count - 1][1]
$field = @{}
foreach ($match in [regex]::Matches($header, '(\w+)="?([^",]*)"?')) { $field[$match.Groups[1].Value] = $match.Groups[2].Value }
$sha256 = [System.Security.Cryptography.SHA256]::Create()
$secret = Get-TestHex ([System.Security.Cryptography.MD5]::Create()) 'technician:synthetic-realm:synthetic-password'
$expected = Get-TestHex $sha256 "${secret}:synthetic-nonce:$($field.nc):$($field.cnonce):auth:$(Get-TestHex $sha256 'GET:/api/commands/Login')"
Assert-True ($field.uri -eq '/api/commands/Login') "the login signs its path without the query: $header"
Assert-True ($field.response -eq $expected) "the digest answers the challenge: $header"
Assert-True ($script:LoginStatus -eq 200) "the login reports its status: $($script:LoginStatus)"
Assert-True ($script:DigestScheme -eq 'gen24') "the GEN24 login names its digest: '$($script:DigestScheme)'"

# -- the dump's login -----------------------------------------------------

function Invoke-TestDump([int]$LoginStatus, [hashtable]$Answers, [int]$CommonStatus = 200) {
    # Runs the dump against faked answers up to the file and keeps what it would export.
    # A prompt no answer names gets Enter, its default.
    $script:Reads = New-Object System.Collections.Generic.List[object]
    $script:Export = @{ Role = 'not exported' }
    $script:SecretHasher = $null
    $script:InverterHost = '192.0.2.1'
    & {
        function Read-Host([string]$Prompt, [switch]$AsSecureString) {
            if ($AsSecureString) {
                $secure = New-Object Security.SecureString
                foreach ($character in 'synthetic-password'.ToCharArray()) { $secure.AppendChar($character) }
                return $secure
            }
            foreach ($key in $Answers.Keys) { if ($Prompt -like "*$key*") { return $Answers[$key] } }
            return ''
        }
        function Read-Endpoint([string]$Path, [bool]$WithLogin) {
            $script:Reads.Add(@($Path, $WithLogin))
            if ($Path -eq '/api/status/common') { return @{ status = $CommonStatus; body = $versions } }
            if ($Path -like '/api/commands/Login*') { return @{ status = $LoginStatus; body = '' } }
            if ($Path -eq $DatamanagerLoginPath -and $WithLogin) {
                $script:Challenged = $true
                return @{ status = $LoginStatus; body = '{}' }
            }
            # A Datamanager's page names an action among its settings.
            if ($Path -eq '/') { return @{ status = 200; body = '"/config/commands/reboot" "/config/meter"' } }
            return @{ status = 200; body = '{}' }
        }
        function Read-Modbus([bool]$Redact, [bool]$Datamanager) {
            $script:ModbusDatamanager = $Datamanager
            return 'synthetic registers'
        }
        function New-ExportText([string]$Login, [bool]$Redact, $Modbus) {
            $script:Export = @{ Role = $Login; Redact = $Redact; Modbus = $Modbus }
            throw 'stopped before the file'
        }
        try { Invoke-Dump 6>$null } catch { if ("$_" -ne 'stopped before the file') { throw } }
    }
}

function Get-PathsReadWithLogin {
    return @($script:Reads | Where-Object { $_[1] -and $_[0] -notlike '/api/commands/*' } | ForEach-Object { $_[0] })
}

$withTechnician = @{ 'need a login' = 'y'; 'customer or technician' = 'technician' }
Invoke-TestDump 200 $withTechnician
Assert-True ($script:SecretHasher -is [System.Security.Cryptography.MD5]) "the dump logs in with the hashing the device names: $($script:SecretHasher)"
Assert-True ($script:Export.Role -eq 'technician') "an accepted login is exported with its role: $($script:Export.Role)"
$withLogin = Get-PathsReadWithLogin
Assert-True (($withLogin -join ',') -eq ($LoginPaths -join ',')) "an accepted login reads the login paths with it: $($withLogin -join ', ')"
Invoke-TestDump 401 $withTechnician
Assert-True ([string]::IsNullOrEmpty($script:Export.Role)) "a refused login is exported without a role: $($script:Export.Role)"
$withLogin = Get-PathsReadWithLogin
Assert-True ($withLogin.Count -eq 0) "a refused login reads nothing with it: $($withLogin -join ', ')"

# Enter at the role question: the customer login.
Invoke-TestDump 200 @{ 'need a login' = 'y' }
Assert-True ($script:Export.Role -eq 'customer') "Enter at the role question logs in as customer: $($script:Export.Role)"

# Enter at every question: the file is meant for an issue.
Invoke-TestDump 200 @{}
Assert-True ([string]::IsNullOrEmpty($script:Export.Role) -and (Get-PathsReadWithLogin).Count -eq 0) "Enter logs in nowhere: $($script:Export.Role)"
Assert-True ($script:Export.Modbus -eq 'synthetic registers') "Enter reads the registers too: $($script:Export.Modbus)"
Assert-True ($script:ModbusDatamanager -eq $false) "an inverter with the GEN24 web interface reads Modbus as one: $($script:ModbusDatamanager)"
Assert-True ($script:Export.Redact -eq $true) "Enter keeps the replacement on: $($script:Export.Redact)"
Invoke-TestDump 200 @{ 'Modbus TCP' = 'n'; 'Replace serial' = 'n' }
Assert-True ($null -eq $script:Export.Modbus) "n reads no registers: $($script:Export.Modbus)"
Assert-True ($script:Export.Redact -eq $false) "n turns the replacement off: $($script:Export.Redact)"

# -- a Datamanager ---------------------------------------------------------

function Get-DigestFields([string]$Header) {
    $fields = @{}
    foreach ($match in [regex]::Matches($Header, '(\w+)="?([^",]*)"?')) { $fields[$match.Groups[1].Value] = $match.Groups[2].Value }
    return $fields
}

function Get-StandardHeader([string]$Challenge) {
    # The header the tool answers a plain digest challenge with, as service.
    $script:Role = 'service'
    $script:Password = 'synthetic-password'
    $script:DigestScheme = 'standard'
    $script:Requests = New-Object System.Collections.Generic.List[object]
    & {
        function Send-Get([string]$Path, [string]$Authorization) {
            $script:Requests.Add(@($Path, $Authorization))
            $response = New-Object System.Net.Http.HttpResponseMessage ([System.Net.HttpStatusCode]::OK)
            if (-not $Authorization) {
                $response.StatusCode = [System.Net.HttpStatusCode]::Unauthorized
                [void]$response.Headers.TryAddWithoutValidation('WWW-Authenticate', $Challenge)
            }
            $response.Content = New-Object System.Net.Http.StringContent '{}'
            return $response
        }
        $null = Read-Endpoint '/config/exportlimit/' $true
    }
    return [string]$script:Requests[$script:Requests.Count - 1][1]
}

$md5 = [System.Security.Cryptography.MD5]::Create()
$header = Get-StandardHeader 'Digest realm="synthetic-realm", nonce="synthetic-nonce", qop="auth"'
$field = Get-DigestFields $header
$ha1 = Get-TestHex $md5 'service:synthetic-realm:synthetic-password'
$expected = Get-TestHex $md5 "${ha1}:synthetic-nonce:$($field.nc):$($field.cnonce):auth:$(Get-TestHex $md5 'GET:/config/exportlimit/')"
Assert-True ($field.response -eq $expected) "a plain digest without an algorithm is MD5: $header"
Assert-True ($field.uri -eq '/config/exportlimit/' -and $field.username -eq 'service') "a plain digest signs the path as service: $header"
Assert-True ($script:Challenge.realm -eq 'synthetic-realm' -and -not $script:Challenge.ContainsKey('nonce')) 'the challenge is kept without its nonce'

$header = Get-StandardHeader 'Digest realm="synthetic-realm", nonce="synthetic-nonce", qop="auth", algorithm=SHA-256'
$field = Get-DigestFields $header
$ha1 = Get-TestHex $sha256 'service:synthetic-realm:synthetic-password'
$expected = Get-TestHex $sha256 "${ha1}:synthetic-nonce:$($field.nc):$($field.cnonce):auth:$(Get-TestHex $sha256 'GET:/config/exportlimit/')"
Assert-True ($field.response -eq $expected -and $field.algorithm -eq 'SHA-256') "a plain digest named SHA-256 hashes with it: $header"

$header = Get-StandardHeader 'Digest realm="synthetic-realm", nonce="synthetic-nonce"'
$field = Get-DigestFields $header
$ha1 = Get-TestHex $md5 'service:synthetic-realm:synthetic-password'
$expected = Get-TestHex $md5 "${ha1}:synthetic-nonce:$(Get-TestHex $md5 'GET:/config/exportlimit/')"
Assert-True ($field.response -eq $expected -and -not $field.qop) "a plain digest without qop answers without it: $header"

$header = Get-StandardHeader 'Digest realm="synthetic-realm", nonce="synthetic-nonce", algorithm=SHA-512-256'
Assert-True (-not $header) "a digest the tool does not know is not answered: $header"

function Invoke-TestLogin([string[]]$Answers, [string[]]$Candidates = @('/config/meter', '/status/version')) {
    # Each answer: a status, with "+" when the device asked for the digest.
    $script:Tries = New-Object System.Collections.Generic.List[string]
    $script:Answers = $Answers
    & {
        function Read-Endpoint([string]$Path, [bool]$WithLogin) {
            $script:Tries.Add("$($script:DigestScheme) $Path")
            $answer = $script:Answers[$script:Tries.Count - 1]
            $script:Challenged = $answer.EndsWith('+')
            return @{ status = [int]$answer.TrimEnd('+'); body = '' }
        }
        $script:Scheme = Invoke-DatamanagerLogin $Candidates
    }
    return $script:Scheme
}
$scheme = Invoke-TestLogin @('401+', '401+', '200+')
$tried = $script:Tries -join ','
Assert-True ($scheme -eq 'gen24-sha256' -and $tried -eq 'standard /config/exportlimit/,gen24-md5 /config/exportlimit/,gen24-sha256 /config/exportlimit/') "a refused digest is followed by the next: $scheme after $tried"
$scheme = Invoke-TestLogin @('200+')
Assert-True ($scheme -eq 'standard' -and $script:Tries.Count -eq 1) "an accepted digest stops the tries: $($script:Tries -join ', ')"
$scheme = Invoke-TestLogin @('404', '200+')
Assert-True ($scheme -eq 'standard' -and $script:Tries[1] -eq 'standard /config/meter') "a missing export limit is followed by another setting: $($script:Tries -join ', ')"
$scheme = Invoke-TestLogin @('200', '401+', '200+')
Assert-True ($scheme -eq 'gen24-md5') "a setting read without a login proves no login: $scheme after $($script:Tries -join ', ')"
$scheme = Invoke-TestLogin @('404', '404')
Assert-True ($null -eq $scheme -and $script:Tries.Count -eq 2) "no setting asking for the digest is no login, with one try each: $($script:Tries -join ', ')"
Assert-True ($script:LoginOutcome -eq 'unverified') "no setting asking for the digest leaves the login unverified: $($script:LoginOutcome)"
$scheme = Invoke-TestLogin @('401+', '401+', '401+')
Assert-True ($null -eq $scheme -and $script:LoginStatus -eq 401) "every digest refused is no login: $scheme"
Assert-True ($script:LoginOutcome -eq 'refused') "every digest refused reads as refused: $($script:LoginOutcome)"
$scheme = Invoke-TestLogin @('500+', '404')
Assert-True ($null -eq $scheme -and $script:LoginOutcome -eq 'unverified') "a device error after the challenge leaves the login unverified: $($script:LoginOutcome)"
$text = Get-LoginOutcomeText 'unverified'
Assert-True ($text -like '*could not be verified*' -and $text -notlike '*no setting*') "an unverified login names no cause: $text"
Assert-True ((Get-LoginOutcomeText 'refused') -like '*refused*') "a refused login says so: $(Get-LoginOutcomeText 'refused')"
$scheme = Invoke-TestLogin @('200+')
Assert-True ($script:LoginOutcome -eq 'accepted') "an accepted digest reads as accepted: $($script:LoginOutcome)"

& {
    function Read-Endpoint([string]$Path, [bool]$WithLogin) {
        $bodies = @{
            '/' = '<script src="app.js"></script><script src="https://cdn.example/x.js"></script> "/config/meter"'
            '/app.js' = "get('/config/powerunit/'); get(`"/status/version`"); post('/config/commands/reboot'); post('/config/reset/all')"
        }
        $script:Asked += , $Path
        return @{ status = 200; body = $bodies[$Path] }
    }
    $script:Asked = @()
    $script:Found = Find-DatamanagerPaths
}
$expected = '/config/commands/reboot,/config/meter,/config/powerunit/,/config/reset/all,/status/version'
Assert-True (($script:Found -join ',') -eq $expected) "the paths the interface names are listed, the two asked for apart: $($script:Found -join ', ')"
Assert-True (($script:Asked -join ',') -eq '/,/app.js') "only the device's own scripts are read: $($script:Asked -join ', ')"

function Find-TestPaths([hashtable]$Pages) {
    # Discovery against the given pages; a value is a body, or @(path after redirects, body).
    $script:InverterHost = '192.0.2.1'
    $script:Asked = @()
    & {
        function Read-Endpoint([string]$Path, [bool]$WithLogin) {
            $script:Asked += , $Path
            $page = $Pages[$Path]
            if ($page -is [array]) { return @{ status = 200; body = $page[1]; path = $page[0] } }
            return @{ status = 200; body = $page; path = $Path }
        }
        $script:Found = Find-DatamanagerPaths
    }
    return $script:Found
}

$found = Find-TestPaths @{ '/' = '<script src="app.js?v=3"></script>'; '/app.js?v=3' = '"/config/meter"' }
Assert-True ($found -contains '/config/meter') "a script with a version query is read: $($script:Asked -join ', ')"
$found = Find-TestPaths @{ '/' = @('/ui/index.html', '<script src="app.js"></script>'); '/ui/app.js' = '"/config/meter"' }
Assert-True ($found -contains '/config/meter') "a script beside a redirected page is read there: $($script:Asked -join ', ')"
$found = Find-TestPaths @{ '/' = '<script src="//cdn.example/x.js"></script><script src="http://cdn.example/y.js"></script>' }
Assert-True (($script:Asked -join ',') -eq '/') "a script of another host is not read: $($script:Asked -join ', ')"
$script:InverterHost = '192.0.2.1'
$found = Find-TestPaths @{ '/' = '<script src="http://192.0.2.1/abs.js"></script><script src="//192.0.2.1/rel.js"></script>'; '/abs.js' = '"/config/meter"'; '/rel.js' = '"/config/powerunit"' }
Assert-True ($found -contains '/config/meter' -and $found -contains '/config/powerunit') "a script the device names by its own address is read: $($script:Asked -join ', ')"

$many = -join (1..85 | ForEach-Object { "'/config/a{0:d3}' " -f $_ })
$found = Find-TestPaths @{ '/' = $many }
Assert-True ($found.Count -eq $DatamanagerMaxPaths) "the list of named paths stops at the cap: $($found.Count) paths"
Assert-True ($script:PathsLeftOut -eq 85 - $DatamanagerMaxPaths) "the paths left out are counted: $($script:PathsLeftOut)"

# -- the export -----------------------------------------------------------

$script:InverterHost = '192.0.2.1'
$script:Challenge = @{ realm = 'Datamanager LAB0000012345'; domain = 'http://192.0.2.1/'; qop = 'auth' }
$script:DigestScheme = 'standard'
$script:PathsLeftOut = 3
$export = New-ExportText 'service' $true $null @('/config/info') @(200) @('{"serial":"LAB0000012345"}')
Assert-True (Test-ValidJson $export) "the export with a challenge is valid JSON: $export"
Assert-True (-not $export.Contains('LAB0000012345') -and -not $export.Contains('192.0.2.1')) "the challenge is redacted like the answers: $export"
Assert-True ($export.Contains('"paths_left_out": 3')) "the export names the paths left out: $export"
$script:PathsNamed = @('/config/meter', '/config/commands/reboot')
$export = New-ExportText 'service' $true $null @('/config/info') @(200) @('{}')
Assert-True ((Test-ValidJson $export) -and $export.Contains('"paths_named": ["/config/meter", "/config/commands/reboot"]')) "the export lists the paths the interface names: $export"
$script:PathsNamed = @()
$export = New-ExportText 'service' $false $null @('/config/info') @(200) @('{"serial":"LAB0000012345"}')
Assert-True ($export.Contains('Datamanager LAB0000012345')) "without redaction the challenge is kept: $export"
$script:Challenge = $null
$script:PathsLeftOut = 0

$withService = @{ 'Datamanager' = 'y' }
Invoke-TestDump 200 $withService 404
Assert-True ($script:Export.Role -eq 'service') "Enter at the Datamanager's role logs in as service: $($script:Export.Role)"
$withLogin = Get-PathsReadWithLogin
Assert-True ($withLogin -contains '/config/exportlimit/' -and $withLogin -contains '/config/batteries') "a Datamanager's settings are read with its login: $($withLogin -join ', ')"
Assert-True (-not ($withLogin | Where-Object { $_ -like '/api/config/*' })) "a Datamanager is not asked the GEN24 settings: $($withLogin -join ', ')"
$settings = @($script:Reads | ForEach-Object { $_[0] } | Where-Object { $_ -match '^/(config|status)/' } | Sort-Object -Unique)
Assert-True (($settings -join ',') -eq ((@($DatamanagerPaths) | Sort-Object) -join ',')) "a Datamanager is read only at the two settings asked for: $($settings -join ', ')"
Assert-True ($script:PathsNamed -contains '/config/commands/reboot') "a path the interface names is listed, not read: $($script:PathsNamed -join ', ')"
Invoke-TestDump 401 $withService 404
Assert-True ([string]::IsNullOrEmpty($script:Export.Role)) "a refused Datamanager login is exported without a role: $($script:Export.Role)"
$read = @($script:Reads | ForEach-Object { $_[0] })
Assert-True ($read -contains '/config/exportlimit/') "a refused Datamanager login still reads its paths: $($read -join ', ')"
Invoke-TestDump 200 @{} 404
Assert-True ([string]::IsNullOrEmpty($script:Export.Role) -and (Get-PathsReadWithLogin).Count -eq 0) "Enter logs in nowhere on a Datamanager: $($script:Export.Role)"
Assert-True ($script:ModbusDatamanager -eq $true) "a Datamanager reads Modbus as one: $($script:ModbusDatamanager)"

# -- read only -------------------------------------------------------------

# The login is the one command the tool calls, and it is not on these lists.
$commands = @($PublicPaths + $LoginPaths) | Where-Object { $_ -like '/api/commands/*' }
Assert-True (@($commands).Count -eq 0) "no command endpoint is read: $($commands -join ', ')"
$actions = @($DatamanagerPaths) | Where-Object { $_ -match $DatamanagerSkip }
Assert-True (@($actions).Count -eq 0) "no Datamanager path named like an action is read: $($actions -join ', ')"

# -----------------------------------------------------------------------------------

if ($script:Failures.Count) {
    $script:Failures | ForEach-Object { Write-Host "FAILED: $_" }
    Write-Host "$($script:Failures.Count) of $($script:Checks) checks failed"
    exit 1
}
Write-Host "all $($script:Checks) checks passed (PowerShell $($PSVersionTable.PSVersion))"
