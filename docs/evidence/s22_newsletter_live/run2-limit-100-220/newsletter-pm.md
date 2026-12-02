# 產品經理（PM）電子報（2026-12-02）

給誰：產品經理（PM）

## 本期重點

- 資安認證正成為工業電腦與網路設備的門檻：研華 MIC-770 與 UNO-2000 已取得 IEC 62443-4-1-ML2 與 4-2，我們的工業電腦線需盡快盤點認證缺口。
- 歐盟 CRA 與 EN 50770-x 把防火牆、VPN 端點、工業路由器列為重要產品，Article 14 通報自 11 September 2026 起適用，SBOM 義務自 11 December 2027 起，產品線要補通報與 SBOM 流程。
- 明尼蘇達水務事件顯示蜂巢式數據機直連 PLC 是風險入口，蜂巢式路由器可強化私有 APN、ZTNA 與內建防火牆等安全定位。
- Belden 與 Tulip 合作切入遺留設備資料擷取，協議網關與 Remote I/O 可補強棕地連線與資料整合方案。
- Wi-Fi 8 以超高可靠度與 Multi-AP 為主軸，工業自動化被視為空白應用，工業無線產品路線可提早對齊 IEEE 802.11bn。

## 推薦報告

### Deciphering the coordinated multi-facility Operational Technology incident targeting Minnesota community water systems

發布單位：Shieldworkz｜發布日期：2026-11-12

**為什麼要看：**事件分析點名蜂巢式數據機直連 PLC 形成未受監控的邊界，對蜂巢式路由器的安全功能與預設設定有直接啟發。

2026 年 7 月 26 日至 27 日，明尼蘇達超過 30 個水務系統遭協同攻擊，蜂巢式遙測與遠端 SCADA 連線中斷。報告研判最可能是共用 MSP 或遠端管理軟體遭入侵，也可能是暴露的蜂巢式數據機被利用。建議隔離數據機，阻擋 Modbus、DNP3、EtherNet/IP 直接暴露網際網路。美國水務有超過 50,000 個分散的公用事業，資安資源薄弱。

[原文連結](https://shieldworkz.com/blogs/deciphering-the-coordinated-multi-facility-operational-technology-incident-targeting-minnesota-community-water-systems)

### Belden和Tulip帮助制造商根据遗留设备数据采取行动

發布單位：junligw.cn｜發布日期：2026-11-06

**為什麼要看：**Belden 旗下 CloudRail 與 Tulip 合作，從連線延伸到 OT 資料擷取，協議網關與 Remote I/O 組合需檢視是否有類似的應用整合方案。

Belden 的 CloudRail 與前線營運平台 Tulip 合作，協助生命科學與消費品製造商在不中斷生產下，把遺留設備連到現代應用，可連接不同工業協議的大量感測器資料。早期部署 OEE 改善幅度為 5% 到 15%，缺陷減少率為 15% 至 20%，吞吐量提升為 10% 到 15%。

[原文連結](https://junligw.cn/gongsi/91.html)

### UL Solutions 向研華科技頒發 IEC 62443 認證 助其深化資安防線並佈局歐盟網路韌性法案 | UL Solutions Taiwan

發布單位：UL Solutions Taiwan｜發布日期：2026-11-05

**為什麼要看：**競品研華 MIC-770 與 UNO-2000 已取得 IEC 62443-4-1-ML2 與 4-2 雙認證，自家工業電腦的認證時程需立即對照。

UL Solutions Taiwan 向研華頒發 IEC 62443-4-1-ML2 與 IEC 62443-4-2 認證，涵蓋 MIC-770 與 UNO-2000 兩大系列。ML2 代表資安開發流程可管理、文件化且可被稽核，認證以「由設計導入安全」貫穿架構規劃到部署與維護。稿件指出歐盟 CRA 即將全面上路，資安成為進入全球供應鏈的門檻。

[原文連結](https://taiwan.ul.com/news/ul-solutions-issues-iec-62443-industrial-cybersecurity-certification-to-advantech-2026/)

### How IEC 62443 supports manufacturers implementing the Cyber ...

發布單位：Medium｜發布日期：2026-10-27

**為什麼要看：**EN 50770-x 產品檔案涵蓋防火牆、VPN 端點與工業路由器，PM 可據此判斷自家產品是否落入 CRA 重要或關鍵類別。

IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準。EN 50770-x 為垂直標準，涵蓋防火牆、SIEM、VPN 端點與工業路由器。EN 版新增安全風險管理實務與適用性評估，每項要求加入評估產出物與驗收準則，Annex H 提供威脅清單並對照 CRA 基本要求。文章也提出六步驟安全工程流程，協助備妥合規證據。

[原文連結](https://fluchsfriction.medium.com/how-iec-62443-supports-manufacturers-implementing-the-cyber-resilience-act-cra-31ea8f02940a)

### Industrial Network Market Size, Share & Forecast 2026-2035

發布單位：DataM Intelligence｜發布日期：2026-11-13

**為什麼要看：**報告把 Moxa、Belden、HMS Networks、Advantech 列為高潛力廠商，並指出法規推動工業防火牆與管理型交換器需求，可對照自家產品組合。

全球工業網路市場 2025 年達 US$ 41.5 billion，預計 2035 年達 US$ 260.7 billion，CAGR 為 20.3%。北美占 34.7%，亞太 CAGR 預計 21.2%，硬體約占 47.8%。市場由固定現場匯流排轉向工業乙太網路、TSN 與零信任 OT。IEC 62443 與 NIS2 推動分段式架構、工業防火牆與管理型交換器需求。

[原文連結](https://www.datamintelligence.com/research-report/industrial-network-market)

### IEC 62443 Explained: Parts, Security Levels, Certification

發布單位：Tributech｜發布日期：2026-11-04

**為什麼要看：**CENELEC 以 IEC 62443 為基礎為防火牆、路由器與 VPN 制定 OT 規範，且標書常要求 SL-C，影響認證與規格規劃。

IEC 62443 以 SL 1 至 SL 4 依攻擊者能力分級，並以七項基礎需求衡量。產品供應商主要對應 4-1 與 4-2，系統對應 3-3。資產擁有者常在標書要求元件最低 SL-C 或供應商符合 4-1。CENELEC 正為防火牆、路由器與 VPN 制定 OT 規範，認證途徑包括 ISASecure、IECEE 與測試實驗室方案。

[原文連結](https://www.tributech.io/blog/iec-62443)

### EU CRA SBOM Requirements: Formats, Fields, Deadlines

發布單位：Cybeats Technologies Inc.｜發布日期：2026-09-12

**為什麼要看：**SBOM 須每個產品版本各一份且不得含漏洞資訊，Article 14 通報自 11 September 2026 起適用，產品與流程都要補齊。

CRA 未指定 SBOM 格式，BSI TR-03183-2 接受 CycloneDX 與 SPDX。漏洞資料應放在 CSAF 或 VEX，每個產品版本需各自 SBOM。Article 14 要求 24 hours 預警、72 hours 通報，已遭利用漏洞最終報告在修補措施可用後 14 days 內，嚴重事件則為通報後一個月。SBOM 義務自 11 December 2027 起，罰款最高 EUR 15 000 000 或 2,5 %。

[原文連結](https://www.cybeats.com/eu-cra-sbom-requirements)

### Wi-Fi 8 Devices Market Size & Forecast 2035

發布單位：DataM Intelligence｜發布日期：2026-08-12

**為什麼要看：**報告視工業自動化為 Wi-Fi 8 空白應用，需要干擾環境下的低延遲可靠無線，可用來決定工業無線何時佈局。

Wi-Fi 8 裝置市場 2025 年為 US$ 24.85 million，預估 2035 年達 US$ 32,754.56 million，CAGR 為 109.13%。路由器占 43.0%，Mesh 系統 CAGR 預估最高，為 120.0%，亞太占 41.65%。標準與生態系不成熟被列為阻力 30%，產品路線需對齊 IEEE 802.11bn 規格演進。

[原文連結](https://www.datamintelligence.com/research-report/wi-fi-8-devices-market)
