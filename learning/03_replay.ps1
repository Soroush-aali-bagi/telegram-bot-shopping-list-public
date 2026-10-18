# Run from the project folder. Override WebhookUrl for the SQLite lesson.
param([string]$WebhookUrl = 'http://127.0.0.1:8081/webhook')
$script:LessonWebhookUrl = $WebhookUrl
$script:LessonUpdateId = 2000
function Send-LessonMessage {
    param([string]$Text, [long]$ChatId = 123456)
    $script:LessonUpdateId += 1
    $lessonPayload = @{
        update_id = $script:LessonUpdateId
        message = @{
            message_id = $script:LessonUpdateId
            from = @{ id = $ChatId; is_bot = $false; first_name = 'Practice User' }
            chat = @{ id = $ChatId; type = 'private' }
            text = $Text
        }
    } | ConvertTo-Json -Depth 5
    Invoke-RestMethod -Method Post -Uri $script:LessonWebhookUrl `
        -ContentType 'application/json; charset=utf-8' `
        -Body ([System.Text.Encoding]::UTF8.GetBytes($lessonPayload))
}

Write-Host 'Adding two items to the first chat:'
$lessonAdd = Send-LessonMessage '/add milk, eggs'
$lessonAdd | ConvertTo-Json
# Extract the ID allocated to milk so this replay also works on a nonempty store.
$lessonItemId = [regex]::Match($lessonAdd.text, '(?m)^(\d+)\.').Groups[1].Value
if (-not $lessonItemId) { throw 'Expected an allocated item ID in the add response.' }

Write-Host 'Listing the first chat:'
Send-LessonMessage '/list' | ConvertTo-Json
Write-Host 'The second chat has its own list:'
Send-LessonMessage '/list' -ChatId 654321 | ConvertTo-Json
Write-Host 'The second chat cannot remove the first chat item:'
Send-LessonMessage "/done $lessonItemId" -ChatId 654321 | ConvertTo-Json
Write-Host 'The first chat removes its own item:'
Send-LessonMessage "/done $lessonItemId" | ConvertTo-Json
Write-Host 'Remaining items:'
Send-LessonMessage '/list' | ConvertTo-Json

# Dot-source this file to retain Send-LessonMessage for interactive experiments.
