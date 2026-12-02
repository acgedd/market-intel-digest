# 產品經理（PM）電子報（2026-12-02）

給誰：產品經理（PM）

## 本期重點

- 資安認證正成為工業電腦與網路設備的門檻：研華 MIC-770 與 UNO-2000 已取得 IEC 62443-4-1-ML2 與 4-2，我們的工業電腦與網路產品線要盡快盤點認證進度。
- 防火牆、VPN 端點與工業路由器可能被列為 CRA 重要或關鍵產品，EN 50770-x 與 CENELEC 規範成形，認證路線需提前規劃。
- CRA 要求每個產品版本各有 SBOM，漏洞資訊另放 CSAF 或 VEX，Article 14 通報自 11 September 2026 起適用，產品安全流程與韌體發版要配合。
- 明尼蘇達水務事件顯示蜂巢式數據機直連 PLC 是風險缺口，蜂巢式路由器可強化私有 APN、防火牆與遠端存取管控等安全功能。
- Belden 以 CloudRail 搭配 Tulip 切入遺留設備資料擷取，協議網關與 Remote I/O 要思考從連線延伸到資料與應用整合。

## 推薦報告

### Deciphering the coordinated multi-facility Operational Technology incident targeting Minnesota community water systems

發布單位：Shieldworkz｜發布日期：2026-11-12

**為什麼要看：**事件點名蜂巢式數據機直連 PLC 形成未受監控的邊界，是蜂巢式路由器的安全功能缺口，可檢視預設隔離與遠端存取設計。

2026 年 7 月明尼蘇達有超過 30 個水務系統在 July 27, 2026 前後遭協同攻擊，蜂巢式遙測與遠端 SCADA 中斷。研判為共用 MSP 或遠端管理軟體遭入侵，也可能是蜂巢式數據機暴露。建議隔離數據機、阻擋 Modbus、DNP3、EtherNet/IP 直接暴露。美國水務有超過 50,000 個分散的公用事業。

[原文連結](https://shieldworkz.com/blogs/deciphering-the-coordinated-multi-facility-operational-technology-incident-targeting-minnesota-community-water-systems)

### Belden和Tulip帮助制造商根据遗留设备数据采取行动

發布單位：junligw.cn｜發布日期：2026-11-06

**為什麼要看：**Belden 把 CloudRail 與 Tulip 結合，從連線延伸到 OT 資料與應用，協議網關與 Remote I/O 的定位要重新比對。

Belden 旗下 CloudRail 與前線營運平台 Tulip 合作，協助生命科學與消費品製造商不中斷生產，把遺留設備連到現代應用，可接多種工業協議的感測器資料。早期部署 OEE 改善 5% 到 15%，缺陷減少 15% 至 20%，吞吐量提升 10% 到 15%。

[原文連結](https://junligw.cn/gongsi/91.html)

### UL Solutions 向研華科技頒發 IEC 62443 認證 助其深化資安防線並佈局歐盟網路韌性法案 | UL Solutions Taiwan

發布單位：UL Solutions Taiwan｜發布日期：2026-11-05

**為什麼要看：**競品研華工業電腦已取得 IEC 62443-4-1-ML2 與 4-2 雙認證，自家工業電腦的認證時程與 CRA 準備要立即對照。

UL Solutions 向研華頒發 IEC 62443-4-1-ML2 與 IEC 62443-4-2 認證，涵蓋 MIC-770 與 UNO-2000 系列。ML2 代表資安開發流程可管理、文件化且可稽核，並以「由設計導入安全」貫穿產品生命週期。稿件指出歐盟 CRA 全面上路後，資安將是進入全球供應鏈的門檻。

[原文連結](https://taiwan.ul.com/news/ul-solutions-issues-iec-62443-industrial-cybersecurity-certification-to-advantech-2026/)

### How IEC 62443 supports manufacturers implementing the Cyber ...

發布單位：Medium｜發布日期：2026-10-27

**為什麼要看：**EN 50770-x 產品檔案涵蓋防火牆、VPN 端點與工業路由器，可用來判斷我們的產品是否落入 CRA 重要或關鍵類別。

IEC 62443-4-1 與 4-2 正被改編為 CRA 調和標準。EN 50770-x 為垂直標準，涵蓋防火牆、SIEM、VPN 端點與工業路由器。EN 版新增安全風險管理與適用性評估，每項要求附評估產出物與驗收準則，Annex H 提供威脅清單。文章也提出六步驟安全工程流程。

[原文連結](https://fluchsfriction.medium.com/how-iec-62443-supports-manufacturers-implementing-the-cyber-resilience-act-cra-31ea8f02940a)

### Industrial Network Market Size, Share & Forecast 2026-2035

發布單位：DataM Intelligence｜發布日期：2026-11-13

**為什麼要看：**報告列出 Moxa、Belden、HMS Networks、Advantech 為高潛力廠商，並指出法規帶動防火牆與管理型交換器需求，可對照產品組合。

全球工業網路市場 2025 年為 US$ 41.5 billion，預計 2035 年達 US$ 260.7 billion，CAGR 20.3%。北美占 34.7%，亞太 CAGR 21.2%，硬體約占 47.8%。市場轉向工業乙太網路、TSN 與零信任 OT，IEC 62443 與 NIS2 推動分段架構與工業防火牆需求。

[原文連結](https://www.datamintelligence.com/research-report/industrial-network-market)

### IEC 62443 Explained: Parts, Security Levels, Certification

發布單位：Tributech｜發布日期：2026-11-04

**為什麼要看：**CENELEC 正為防火牆、路由器與 VPN 制定 OT 規範，資產擁有者標書常要求 SL-C，認證規劃要看這些要求。

IEC 62443 以 SL 1 至 SL 4 依攻擊者能力分級，並有七項基礎需求。產品供應商主要對應 4-1 與 4-2，系統對應 3-3。資產擁有者常在標書要求元件最低 SL-C 或供應商符合 4-1。CENELEC 以此為基礎為防火牆、路由器與 VPN 制定規範，認證途徑有 ISASecure、IECEE 與實驗室方案。

[原文連結](https://www.tributech.io/blog/iec-62443)

### EU CRA SBOM Requirements: Formats, Fields, Deadlines

發布單位：Cybeats Technologies Inc.｜發布日期：2026-09-12

**為什麼要看：**SBOM 須每個產品版本各一份且不得含漏洞資訊，通報期限已生效，韌體發版與 PSIRT 流程要調整。

BSI TR-03183-2 接受 CycloneDX 與 SPDX，SBOM 不得含漏洞資訊，需另放 CSAF 或 VEX。Article 14 自 11 September 2026 起適用：24 hours 預警、72 hours 通報，已遭利用漏洞最終報告在措施可用後 14 days 內。SBOM 義務自 11 December 2027 起，罰款最高 EUR 15 000 000 或 2,5 %。

[原文連結](https://www.cybeats.com/eu-cra-sbom-requirements)

### Wi-Fi 8 Devices Market Size & Forecast 2035

發布單位：DataM Intelligence｜發布日期：2026-08-12

**為什麼要看：**報告視工業自動化為 Wi-Fi 8 空白應用，需要干擾環境下的低延遲可靠無線，可評估工業無線的產品路線與時機。

Wi-Fi 8 裝置市場從 US$ 24.85 million 成長到 US$ 32,754.56 million，CAGR 109.13%。路由器占 43.0%，Mesh 系統 CAGR 120.0%，亞太占 41.65%。標準與生態系不成熟被列為 30% 的阻力，建議產品路線配合 IEEE 802.11bn 規格演進，工業自動化是未來空白應用。

[原文連結](https://www.datamintelligence.com/research-report/wi-fi-8-devices-market)
