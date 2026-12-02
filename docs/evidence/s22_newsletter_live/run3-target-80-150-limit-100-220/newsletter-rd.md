# 研發（R&D）電子報（2026-12-02）

給誰：研發（R&D）

## 本期重點

- IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準（EN 50770-x 系列），防火牆、路由器、VPN 端點的開發流程與威脅分析需對照新增的風險管理與適用性評估。
- EU CRA 的 SBOM 與通報要求已有具體技術基準：BSI TR-03183-2 接受 CycloneDX 與 SPDX，Article 14 通報自 11 September 2026 起適用，SBOM 義務自 11 December 2027 起，韌體發布流程需能產出每個版本各自的 SBOM。
- Wi-Fi 8（IEEE 802.11bn）以 UHR 與 Multi-AP 協調為主軸，標準仍未成熟，工業無線產品路線圖宜追蹤規格變化，暫不宜綁定平台。
- 蜂巢式數據機直連 PLC 形成未受監控的 OT 邊界，蜂巢式路由器的預設設定、對外暴露協議與第三方遠端管理存取設計需要重新檢視。
- 同業已取得 IEC 62443-4-1 ML2 與 4-2 產品認證，顯示安全開發流程成熟度與元件等級認證已成為產品要求。

## 推薦報告

### IEC 62443 Explained: Parts, Security Levels, Certification

發布單位：Tributech｜發布日期：2026-11-04

**為什麼要看：**整理 IEC 62443 的 SL 1 至 SL 4、4-1、4-2 與 SL-C 要求，以及 CENELEC 為防火牆、路由器、VPN 制定的 OT 規範，需對照韌體與設備設計。

IEC 62443 依攻擊者能力分為 SL 1 至 SL 4，以七項基礎需求衡量。產品供應商主要對應 4-1 與 4-2，系統對應 3-3。資產擁有者常要求元件的最低 SL-C 或供應商符合 4-1。CENELEC 以此標準為基礎，為防火牆、路由器與 VPN 制定 OT 規範。認證途徑有 ISASecure、IECEE 與測試實驗室方案。

[原文連結](https://www.tributech.io/blog/iec-62443)

### EU CRA SBOM Requirements: Formats, Fields, Deadlines

發布單位：Cybeats Technologies Inc.｜發布日期：2026-09-12

**為什麼要看：**CRA 的 SBOM 格式、欄位與通報期限已有具體基準，韌體 SBOM 產出流程與漏洞通報機制需要現在對照。

CRA 未指定 SBOM 格式，BSI TR-03183-2 v2.1.0 接受 CycloneDX 1.6 以上與 SPDX 3.0.1 以上，格式為 JSON 或 XML。SBOM 不含漏洞資訊，漏洞放在 CSAF 或 VEX 文件，每個產品版本各自一份。Article 14 要求 24 hours 預警、72 hours 通報，已遭利用漏洞於措施可用後 14 days 內送最終報告，自 11 September 2026 適用；SBOM 義務自 11 December 2027。

[原文連結](https://www.cybeats.com/eu-cra-sbom-requirements)

### Wi-Fi 8 Devices Market Size & Forecast 2035

發布單位：DataM Intelligence｜發布日期：2026-08-12

**為什麼要看：**說明 Wi-Fi 8 的 UHR、Multi-AP 協調與 IEEE 802.11bn 進度，標準尚未成熟，工業無線路線圖要先追蹤規格而非鎖定平台。

Wi-Fi 8 以超高可靠度（UHR）與 Multi-AP 協調為主軸，企業、工業與高密度場域是部署重點。IEEE 802.11bn 預計 2028 年 5 月核准，Broadcom 與 Qualcomm 已推出平台。生態系與標準化不成熟被列為最大阻力 30%，建議產品路線圖配合規格演進。工業自動化被視為需要干擾環境下低延遲可靠無線的空白應用。

[原文連結](https://www.datamintelligence.com/research-report/wi-fi-8-devices-market)

### How IEC 62443 supports manufacturers implementing the Cyber ...

發布單位：Medium｜發布日期：2026-10-27

**為什麼要看：**IEC 62443-4-1 與 4-2 轉為 EN 版調和標準，新增風險管理、適用性評估與 Annex H 威脅清單，會直接影響開發流程與合規證據。

IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準。EN 50770-x 為垂直標準，涵蓋防火牆、SIEM、VPN 端點與工業路由器。EN 版新增安全風險管理實務與適用性評估，每項要求加入評估產出物與驗收準則。EN IEC 62443-4-2 的 Annex H 提供威脅清單，並對照 IEC 62443 與 CRA 基本要求。文章也提出六步驟安全工程流程。

[原文連結](https://fluchsfriction.medium.com/how-iec-62443-supports-manufacturers-implementing-the-cyber-resilience-act-cra-31ea8f02940a)

### Deciphering the coordinated multi-facility Operational Technology incident targeting Minnesota community water systems

發布單位：Shieldworkz｜發布日期：2026-11-12

**為什麼要看：**事件顯示蜂巢式數據機直連 PLC 與集中遠端管理軟體是攻擊路徑，蜂巢式路由器的預設設定與遠端存取設計要檢視。

2026 年 7 月明尼蘇達州超過 30 個水務系統在 48 小時內受影響，蜂巢式遙測與遠端 SCADA 連線中斷。報告高信心研判為共用 MSP 或集中遠端管理軟體遭入侵，也可能是暴露的蜂巢式數據機遭利用。蜂巢式數據機直連 PLC 形成未受監控的 OT 邊界，建議隔離數據機，阻擋 Modbus、DNP3、EtherNet/IP 直接暴露網際網路。

[原文連結](https://shieldworkz.com/blogs/deciphering-the-coordinated-multi-facility-operational-technology-incident-targeting-minnesota-community-water-systems)

### Belden和Tulip帮助制造商根据遗留设备数据采取行动

發布單位：junligw.cn｜發布日期：2026-11-06

**為什麼要看：**CloudRail 連接不同工業協議的感測器並擷取資料，顯示協議網關與邊緣產品的整合方向，屬技術動向，優先度較低。

Belden 旗下 CloudRail 與 Tulip 合作，在不中斷生產下把遺留設備連到前線營運應用。方案可連接來自不同工業協議的數千個感測器資料，目標為生命科學與消費品製造商。早期部署 OEE 改善幅度為 5% 到 15%，缺陷減少率為 15% 至 20%，吞吐量提升為 10% 到 15%。顯示網路廠商正從連線延伸到 OT 資料擷取。

[原文連結](https://junligw.cn/gongsi/91.html)

### UL Solutions 向研華科技頒發 IEC 62443 認證 助其深化資安防線並佈局歐盟網路韌性法案 | UL Solutions Taiwan

發布單位：UL Solutions Taiwan｜發布日期：2026-11-05

**為什麼要看：**同業產品取得 IEC 62443-4-1 ML2 與 4-2 認證，可對照開發流程中的漏洞管理、修補更新與 EoL 管理成熟度。

研華 MIC-770 與 UNO-2000 系列取得 IEC 62443-4-1-ML2 與 IEC 62443-4-2 認證。ML2 管理級代表資安開發流程可管理、文件化且可被稽核。認證以「由設計導入安全」為核心，貫穿架構規劃、部署與維護，並對應歐盟 CRA 對連網數位產品資安架構的要求。

[原文連結](https://taiwan.ul.com/news/ul-solutions-issues-iec-62443-industrial-cybersecurity-certification-to-advantech-2026/)
