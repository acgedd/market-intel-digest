請為「$reader」寫電子報建議。下面是這一期要放的 $count 篇報告，已經依順序排好，已經由客戶採用。

<reports>
$reports
</reports>

回答格式（JSON）：
- highlights：本期重點，$highlights_min 到 $highlights_max 點，每點一句話。
- items：每篇一個，順序和 report_id 與上面完全一樣（$title_list）。每個 item 有 report_id、why（為什麼要看）、summary（精簡摘要）。

限制（程式會檢查）：
- 每篇 why 不超過 $why_max 個字。
- 每篇 summary 不超過 $summary_max 個字。
- 數字只能用該篇的「關鍵數據」；本期重點的數字只能用任何一篇的關鍵數據。沒有的數字不要寫。
- 「為什麼要看」禁止使用這些空泛用語：$banned。
