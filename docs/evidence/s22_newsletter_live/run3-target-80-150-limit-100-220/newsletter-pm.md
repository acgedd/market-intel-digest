# 產品經理（PM）電子報（2026-12-02）

給誰：產品經理（PM）

## 本期重點

- 研華 MIC-770 與 UNO-2000 已取得 IEC 62443-4-1-ML2 與 IEC 62443-4-2 認證，自家工業電腦的認證進度需對照補齊。
- CENELEC 與 EN 50770-x 把防火牆、VPN 端點、路由器列入重要產品，這幾條產品線要先判斷是否落入 CRA 重要或關鍵類別。
- CRA 的 Article 14 通報自 11 September 2026 起適用，SBOM 義務自 11 December 2027 起，產品需備妥每個版本的 SBOM 與漏洞通報流程。
- 明尼蘇達水務事件讓蜂巢式數據機直連 PLC 成為風險焦點，蜂巢式路由器可強化隔離、私有連線與遠端存取管控。
- Belden 與 Tulip 合作切入遺留設備資料擷取，協議網關與 Remote I/O 要考慮加強資料整合能力。

## 推薦報告

### Deciphering the coordinated multi-facility Operational Technology incident targeting Minnesota community water systems

發布單位：Shieldworkz｜發布日期：2026-11-12

**為什麼要看：**事件點名蜂巢式數據機直連 PLC 是未受監控的 OT 邊界，蜂巢式路由器產品要補上隔離、阻擋 Modbus、DNP3 暴露與第三方遠端存取管控。

2026 年 7 月明尼蘇達有超過 30 個水務系統遭協同攻擊，蜂巢式遙測與遠端 SCADA 中斷。報告高信心研判為共用 MSP 或集中遠端管理軟體遭入侵，也可能是暴露的蜂巢式數據機被利用。建議隔離蜂巢式數據機，並阻擋工業協議直接暴露網際網路。美國水務業有超過 50,000 個分散的公用事業，資安資源薄弱。

[原文連結](https://shieldworkz.com/blogs/deciphering-the-coordinated-multi-facility-operational-technology-incident-targeting-minnesota-community-water-systems)

### Belden和Tulip帮助制造商根据遗留设备数据采取行动

發布單位：junligw.cn｜發布日期：2026-11-06

**為什麼要看：**Belden 旗下 CloudRail 與 Tulip 合作，從連線延伸到遺留設備資料擷取，可對照協議網關與 Remote I/O 的資料整合缺口。

Belden 的 CloudRail 與 Tulip 合作，協助生命科學與消費品製造商在不中斷生產下，把遺留設備連到前線營運應用，可連接不同工業協議的大量感測器資料。早期部署 OEE 改善 5% 到 15%，缺陷減少 15% 至 20%，吞吐量提升 10% 到 15%。顯示網路廠商正往 OT 資料應用延伸。

[原文連結](https://junligw.cn/gongsi/91.html)

### UL Solutions 向研華科技頒發 IEC 62443 認證 助其深化資安防線並佈局歐盟網路韌性法案 | UL Solutions Taiwan

發布單位：UL Solutions Taiwan｜發布日期：2026-11-05

**為什麼要看：**競品研華工業電腦已取得 IEC 62443-4-1-ML2 與 4-2 雙認證，並鎖定歐盟 CRA，自家工業電腦的認證時程需立即檢視。

UL Solutions 向研華頒發 IEC 62443-4-1-ML2 與 IEC 62443-4-2 認證，涵蓋 MIC-770 與 UNO-2000 系列。ML2 代表資安開發流程可管理、文件化且可被稽核，並以「由設計導入安全」貫穿架構規劃到部署與維護。稿件指出歐盟 CRA 將於 2027 年全面上路，資安成為進入全球供應鏈的門檻。

[原文連結](https://taiwan.ul.com/news/ul-solutions-issues-iec-62443-industrial-cybersecurity-certification-to-advantech-2026/)

### How IEC 62443 supports manufacturers implementing the Cyber ...

發布單位：Medium｜發布日期：2026-10-27

**為什麼要看：**EN 50770-x 產品檔案涵蓋防火牆、VPN 端點與工業路由器，PM 可據此判斷自家產品是否落入 CRA 重要或關鍵類別。

IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準，EN 草案預計 2027 年 1 月下旬發布。EN 50770-x 為垂直標準，涵蓋防火牆、SIEM、VPN 端點與工業路由器。EN 版新增安全風險管理實務與適用性評估，每項要求加入評估產出物與驗收準則，Annex H 提供威脅清單。文章也提出六步驟安全工程流程。

[原文連結](https://fluchsfriction.medium.com/how-iec-62443-supports-manufacturers-implementing-the-cyber-resilience-act-cra-31ea8f02940a)

### Industrial Network Market Size, Share & Forecast 2026-2035

發布單位：DataM Intelligence｜發布日期：2026-11-13

**為什麼要看：**報告將 Moxa、Belden、HMS Networks、Advantech 列為潛力廠商，並指出法規推動工業防火牆與管理型交換器需求，可對照自家產品組合。

全球工業網路市場 2025 年達 US$ 41.5 billion，預計 2035 年達 US$ 260.7 billion，CAGR 20.3%。北美占 34.7%，亞太 CAGR 為 21.2%，硬體占約 47.8%。市場由固定現場匯流排轉向工業乙太網路、TSN 與零信任 OT。IEC 62443 與 NIS2 推動分段式架構、工業防火牆與管理型交換器需求。

[原文連結](https://www.datamintelligence.com/research-report/industrial-network-market)

### IEC 62443 Explained: Parts, Security Levels, Certification

發布單位：Tributech｜發布日期：2026-11-04

**為什麼要看：**客戶標書常要求元件最低 SL-C 或 4-1 符合，CENELEC 又為防火牆、路由器與 VPN 制定 OT 規範，影響認證補強順序。

IEC 62443 以 SL 1 至 SL 4 依攻擊者能力分級，並以七項基礎需求衡量。產品供應商主要對應 4-1 與 4-2，系統對應 3-3。資產擁有者常在標書要求元件最低 SL-C 或供應商符合 4-1。CENELEC 以此為基礎為防火牆、路由器與 VPN 制定 OT 規範，認證途徑包括 ISASecure、IECEE 與測試實驗室方案。

[原文連結](https://www.tributech.io/blog/iec-62443)

### EU CRA SBOM Requirements: Formats, Fields, Deadlines

發布單位：Cybeats Technologies Inc.｜發布日期：2026-09-12

**為什麼要看：**SBOM 須每個產品版本各一份且不得含漏洞資訊，Article 14 通報自 11 September 2026 起適用，產品與 PSIRT 流程都要調整。

CRA 未指定 SBOM 格式，BSI TR-03183-2 接受 CycloneDX 與 SPDX。漏洞資料應放在引用 SBOM 的 CSAF 或 VEX 文件。Article 14 要求 24 hours 預警、72 hours 通報，已遭利用漏洞最終報告在修補措施可用後 14 days 內，嚴重事件則為 72 小時通報後一個月。SBOM 義務自 11 December 2027 起，罰款最高 EUR 15 000 000 或 2,5 %。

[原文連結](https://www.cybeats.com/eu-cra-sbom-requirements)

### Wi-Fi 8 Devices Market Size & Forecast 2035

發布單位：DataM Intelligence｜發布日期：2026-08-12

**為什麼要看：**報告指出工業自動化是 Wi-Fi 8 的未來空白應用，需要干擾環境下的低延遲可靠無線，可評估工業無線路線圖的進場時機。

Wi-Fi 8 裝置市場 2025 年為 US$ 24.85 million，預估 2035 年達 US$ 32,754.56 million，CAGR 109.13%。路由器占 43.0%，Mesh 系統 CAGR 預估最高為 120.0%，亞太占 41.65%。標準與生態系不成熟被列為阻力 30%，需讓產品路線圖對齊 IEEE 802.11bn 規格演進。

[原文連結](https://www.datamintelligence.com/research-report/wi-fi-8-devices-market)
