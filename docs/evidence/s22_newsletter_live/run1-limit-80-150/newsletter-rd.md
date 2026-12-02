# 研發（R&D）電子報（2026-12-02）

給誰：研發（R&D）

## 本期重點

- IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準，防火牆、路由器、VPN 的產品要求與開發流程將受影響，研發應提早對照 SL-C 與 FR 3 完整性條款。
- CRA 的 SBOM 要求以 BSI TR-03183-2 為最具體基準，接受 CycloneDX 與 SPDX，漏洞資料須分離到 CSAF 或 VEX，韌體 SBOM 產出流程要按產品版本設計。
- CRA Article 14 通報期限為 24 hours 預警、72 hours 通報，SBOM 義務則於 11 December 2027 起適用，PSIRT 與韌體更新流程需先備妥。
- Wi-Fi 8（IEEE 802.11bn）以 UHR 與 Multi-AP 協調為主軸，標準尚未成熟，工業無線產品路線圖要跟著規格調整。
- 蜂巢式數據機直連 PLC 形成未受監控的 OT 邊界，蜂巢式路由器的預設帳密、遠端存取與對外暴露的工業協議需在設計上收斂。

## 推薦報告

### IEC 62443 Explained: Parts, Security Levels, Certification

發布單位：Tributech｜發布日期：2026-11-04

**為什麼要看：**說明 4-1、4-2 的產品要求、SL-C 與 FR 3 完整性條款（SR 3.1、3.4），可直接對照韌體與設備設計，建議現在就看。

IEC 62443 依攻擊者能力分 SL 1 至 SL 4，以七項基礎需求衡量。產品供應商對應 4-1 與 4-2，系統對應 3-3。標書常要求元件的最低 SL-C。CENELEC 以此為基礎替防火牆、路由器、VPN 制定 OT 規範，認證途徑有 ISASecure、IECEE 與實驗室方案。

[原文連結](https://www.tributech.io/blog/iec-62443)

### EU CRA SBOM Requirements: Formats, Fields, Deadlines

發布單位：Cybeats Technologies Inc.｜發布日期：2026-09-12

**為什麼要看：**列出 BSI TR-03183-2 欄位與 CycloneDX、SPDX 格式，直接影響韌體 SBOM 產出流程，且 24 hours、72 hours 通報期限會牽動 PSIRT 作業。

CRA 未指定 SBOM 格式，BSI TR-03183-2 v2.1.0 接受 CycloneDX 1.6 以上與 SPDX 3.0.1 以上，格式為 JSON 或 XML。SBOM 不含漏洞資訊，漏洞放 CSAF 或 VEX，每個產品版本各自一份。Article 14 自 11 September 2026 適用，SBOM 義務自 11 December 2027 起。

[原文連結](https://www.cybeats.com/eu-cra-sbom-requirements)

### Wi-Fi 8 Devices Market Size & Forecast 2035

發布單位：DataM Intelligence｜發布日期：2026-08-12

**為什麼要看：**說明 UHR、Multi-AP 協調與 IEEE 802.11bn 進度，以及 Broadcom 與 Qualcomm 平台方向，可對照工業無線設計；標準仍未定案，先觀望規格。

Wi-Fi 8 以超高可靠度（UHR）與 Multi-AP 協調為主軸，工業自動化被視為需要干擾環境下低延遲可靠無線的未來應用。IEEE 802.11bn 仍在制定，標準不成熟被列為最大阻力 30%，建議產品路線圖隨規格調整。Broadcom 與 Qualcomm 已推出平台。

[原文連結](https://www.datamintelligence.com/research-report/wi-fi-8-devices-market)

### How IEC 62443 supports manufacturers implementing the Cyber ...

發布單位：Medium｜發布日期：2026-10-27

**為什麼要看：**EN IEC 62443-4-1 新增安全風險管理與適用性評估，4-2 的 Annex H 有威脅清單，可直接調整開發流程與合規證據，建議現在就看。

IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準。EN 50770-x 為垂直標準，涵蓋防火牆、VPN 端點與工業路由器。EN 版每項要求加入評估產出物與驗收準則，4-2 的 Annex H 提供威脅清單並對照 CRA 基本要求。文章另提出六步驟安全工程流程。

[原文連結](https://fluchsfriction.medium.com/how-iec-62443-supports-manufacturers-implementing-the-cyber-resilience-act-cra-31ea8f02940a)

### Deciphering the coordinated multi-facility Operational Technology incident targeting Minnesota community water systems

發布單位：Shieldworkz｜發布日期：2026-11-12

**為什麼要看：**事件揭示蜂巢式數據機直連 PLC 的攻擊路徑，可對照蜂巢式路由器的預設帳密、遠端存取與工業協議暴露設計。

2026 年 7 月明尼蘇達州逾 30 個水務系統遭協同攻擊，蜂巢式遙測與遠端 SCADA 連線中斷。報告高信心研判為共用 MSP 或集中遠端管理軟體遭入侵，也可能是蜂巢式數據機遭利用。建議隔離數據機，阻擋 Modbus、DNP3、EtherNet/IP 直接暴露網際網路。

[原文連結](https://shieldworkz.com/blogs/deciphering-the-coordinated-multi-facility-operational-technology-incident-targeting-minnesota-community-water-systems)

### Belden和Tulip帮助制造商根据遗留设备数据采取行动

發布單位：junligw.cn｜發布日期：2026-11-06

**為什麼要看：**CloudRail 連接不同工業協議的感測器並做邊緣上下文化，可對照協議網關與邊緣產品的資料擷取與整合設計。

Belden 旗下 CloudRail 與 Tulip 合作，在不中斷生產下把遺留設備連到前線營運應用，可連接來自不同工業協議的數千個感測器資料。早期部署 OEE 改善幅度為 5% 到 15%，缺陷減少率為 15% 至 20%，吞吐量提升為 10% 到 15%。

[原文連結](https://junligw.cn/gongsi/91.html)

### UL Solutions 向研華科技頒發 IEC 62443 認證 助其深化資安防線並佈局歐盟網路韌性法案 | UL Solutions Taiwan

發布單位：UL Solutions Taiwan｜發布日期：2026-11-05

**為什麼要看：**列出 IEC 62443-4-1 評鑑範疇與 ML2 管理級定義，可對照自家開發流程的文件化與稽核準備。

研華 MIC-770 與 UNO-2000 系列取得 IEC 62443-4-1-ML2 與 IEC 62443-4-2 認證。ML2 管理級代表資安開發流程可管理、文件化且可被稽核。認證以「由設計導入安全」為核心，貫穿架構規劃、部署與維護，對應 CRA 的要求。

[原文連結](https://taiwan.ul.com/news/ul-solutions-issues-iec-62443-industrial-cybersecurity-certification-to-advantech-2026/)
