# 研發（R&D）電子報（2026-12-02）

給誰：研發（R&D）

## 本期重點

- IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準（EN 50770-x 系列），防火牆、路由器與 VPN 端點的開發流程與元件要求將需對照新增的風險管理與適用性評估。
- CRA 的 SBOM 以 BSI TR-03183-2 為最具體基準，接受 CycloneDX 與 SPDX，Article 14 通報自 11 September 2026 起適用，SBOM 義務自 11 December 2027 起，韌體發布流程需能產出每個版本各自的 SBOM。
- Article 14 要求 24 hours 預警與 72 hours 通報，產品團隊需要內部漏洞受理與通報流程。
- Wi-Fi 8 以 UHR 與 Multi-AP 協調為主軸，IEEE 802.11bn 標準尚未成熟，工業無線產品路線圖需跟隨規格演進。
- 蜂巢式數據機直連 PLC 形成未受監控的 OT 邊界，蜂巢式路由器的預設設定、遠端存取與協議暴露控管應重新檢視。

## 推薦報告

### IEC 62443 Explained: Parts, Security Levels, Certification

發布單位：Tributech｜發布日期：2026-11-04

**為什麼要看：**整理 IEC 62443 的 SL 1 至 SL 4、4-1、4-2 產品要求與 SL-C，並提到 CENELEC 為防火牆、路由器與 VPN 制定 OT 規範，研發應盡早對照韌體與設備設計。

IEC 62443 依攻擊者能力分為 SL 1 至 SL 4，以七項基礎需求衡量。產品供應商主要對應 4-1（開發流程）與 4-2（元件要求），系統對應 3-3。資產擁有者常在標書要求元件的最低 SL-C 或供應商符合 4-1。CENELEC 正以此為基礎，為防火牆、路由器與 VPN 制定 OT 規範，與 CRA 相關。認證途徑有 ISASecure、IECEE 與測試實驗室方案。

[原文連結](https://www.tributech.io/blog/iec-62443)

### EU CRA SBOM Requirements: Formats, Fields, Deadlines

發布單位：Cybeats Technologies Inc.｜發布日期：2026-09-12

**為什麼要看：**說明 CRA 的 SBOM 格式與通報時限，包括 CycloneDX、SPDX 與 BSI TR-03183-2，直接影響韌體建置與漏洞回應流程，建議現在就看。

CRA 未指定 SBOM 格式，BSI TR-03183-2 v2.1.0 為最具體基準，接受 CycloneDX 1.6 以上與 SPDX 3.0.1 以上，格式為 JSON 或 XML。SBOM 不含漏洞資訊，漏洞放在引用 SBOM 的 CSAF 或 VEX，每個產品版本各自一份。Article 14：24 hours 預警、72 hours 通報，已遭利用漏洞的最終報告在措施可用後 14 days 內，嚴重事件則為通報後一個月。11 September 2026 起適用，SBOM 為 11 December 2027。

[原文連結](https://www.cybeats.com/eu-cra-sbom-requirements)

### Wi-Fi 8 Devices Market Size & Forecast 2035

發布單位：DataM Intelligence｜發布日期：2026-08-12

**為什麼要看：**介紹 Wi-Fi 8 的 UHR、Multi-AP 協調與 IEEE 802.11bn 進度，標準尚未成熟，工業無線研發需現在評估平台與規格走向。

Wi-Fi 8 以超高可靠度（UHR）與 Multi-AP 協調為主軸，重點場域包括企業、工業與高密度環境，工業自動化被視為需要干擾環境下低延遲可靠無線的未來應用。IEEE 802.11bn 尚未核准，標準與生態不成熟被列為最大阻力 30%，建議產品路線圖隨規格調整。Broadcom 與 Qualcomm 已推出平台。路由器在 2025 年占 43.0%，早期產品已搭配 UHR、Multi-AP 與多 Gigabit 乙太網路。

[原文連結](https://www.datamintelligence.com/research-report/wi-fi-8-devices-market)

### How IEC 62443 supports manufacturers implementing the Cyber ...

發布單位：Medium｜發布日期：2026-10-27

**為什麼要看：**EN IEC 62443-4-1 新增安全風險管理與適用性評估，4-2 的 Annex H 有威脅清單，研發需評估開發流程與產出物要如何調整。

IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準，EN 50770-x 系列為垂直標準，涵蓋防火牆、SIEM、VPN 端點與工業路由器。EN 版新增安全風險管理實務與適用性評估，每項要求加入評估產出物與驗收準則。EN IEC 62443-4-2 的 Annex H 提供威脅清單，並對照 IEC 62443 與 CRA 基本要求。文章也提出六步驟安全工程流程，協助風險導向決策並備妥合規證據。

[原文連結](https://fluchsfriction.medium.com/how-iec-62443-supports-manufacturers-implementing-the-cyber-resilience-act-cra-31ea8f02940a)

### Deciphering the coordinated multi-facility Operational Technology incident targeting Minnesota community water systems

發布單位：Shieldworkz｜發布日期：2026-11-12

**為什麼要看：**事件分析點出蜂巢式數據機直連 PLC 的攻擊路徑與 Modbus、DNP3、EtherNet/IP 暴露風險，蜂巢式路由器的預設設定與遠端存取設計可對照檢視。

2026 年 7 月明尼蘇達州水務系統遭協同攻擊，超過 30 個系統受影響，蜂巢式遙測與遠端 SCADA 連線中斷，水質未受影響。報告高信心研判為共用 MSP 或集中遠端管理軟體遭入侵，也可能是對外暴露的蜂巢式數據機遭利用。蜂巢式數據機直連 PLC，形成未受監控的 OT 邊界。建議隔離蜂巢式數據機、阻擋 Modbus、DNP3、EtherNet/IP 直接暴露網際網路，並加強第三方遠端存取管控。

[原文連結](https://shieldworkz.com/blogs/deciphering-the-coordinated-multi-facility-operational-technology-incident-targeting-minnesota-community-water-systems)

### Belden和Tulip帮助制造商根据遗留设备数据采取行动

發布單位：junligw.cn｜發布日期：2026-11-06

**為什麼要看：**CloudRail 可從不同工業協議擷取大量感測器資料並做邊緣整合，與協議網關和邊緣產品的資料擷取設計方向相關，但技術細節有限，快速瀏覽即可。

Belden 旗下 CloudRail 與 Tulip 合作，把遺留設備連到現代前線營運應用，不中斷生產。方案可連接來自不同工業協議的數千個感測器資料，顯示工業網路廠商正由連線延伸到 OT 資料擷取與應用整合。早期部署的 OEE 改善幅度為 5% 到 15%，缺陷減少率為 15% 至 20%，吞吐量提升為 10% 到 15%。

[原文連結](https://junligw.cn/gongsi/91.html)

### UL Solutions 向研華科技頒發 IEC 62443 認證 助其深化資安防線並佈局歐盟網路韌性法案 | UL Solutions Taiwan

發布單位：UL Solutions Taiwan｜發布日期：2026-11-05

**為什麼要看：**研華 MIC-770 與 UNO-2000 取得 IEC 62443-4-1-ML2 與 4-2 認證，顯示認證涵蓋流程與產品兩面，研發可對照自身開發流程與稽核準備。

UL Solutions 向研華頒發 IEC 62443-4-1-ML2 與 IEC 62443-4-2 認證，涵蓋 MIC-770 與 UNO-2000 兩大系列。ML2 管理級代表資安開發流程可管理、文件化且可被稽核。認證以「由設計導入安全」為核心，貫穿架構規劃、部署與維護，評鑑範疇包括漏洞管理、修補更新與 EoL 管理。稿件指出歐盟 CRA 即將全面上路，資安成為進入全球供應鏈的門檻。

[原文連結](https://taiwan.ul.com/news/ul-solutions-issues-iec-62443-industrial-cybersecurity-certification-to-advantech-2026/)
