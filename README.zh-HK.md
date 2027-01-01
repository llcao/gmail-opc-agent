[English](README.md) | 繁體中文（香港）

# gmail-opc-agent

**直接用你的個人 Gmail 運作一人公司（OPC）CRM + 客戶服務系統 —— 每月 $0 成本。**

無需 Zendesk，無需 HubSpot，無需繳付高昂的 SaaS 月費，也無需學習複雜的網頁管理後台。
只需要你的個人 **Gmail**、一個 **Coding Agent**（Antigravity、Claude Code、ChatGPT 或 Cursor），以及你電腦上的一個 **本地儀表板**。

- **零 SaaS 費用（$0）** —— 直接在你的 Mac/PC 本地運行，配合免費個人 Gmail 帳戶即可使用。
- **CRM + 客戶服務合而為一** —— 自動記住每位客戶的過往訂單、VIP 身份、公司／個人多個電郵地址，以及你的私人備註。
- **100% 由你掌控** —— Agent 只會在 **Gmail 草稿箱**準備回覆，並在本地暫存退款清單；未經你親自點擊，**絕不會**自動發送電郵或轉帳。
- **極易上手** —— 只需用日常語言提問，在 Gmail 檢查草稿後點擊「傳送」即可。

![gmail-opc-agent 30 秒實機演示](docs/images/demo.gif)

---

## 為何選擇 Gmail + Coding Agent？

市面上大部分客服系統都要求你額外付費購買工具，還要把客戶資料搬到第三方平台。`gmail-opc-agent` 選擇直接建基於 **Gmail**，原因很簡單：

- **Gmail API 功能非常強大（而且免費）** —— Google 為個人帳戶提供完善且結構化的 API，可直接存取精準搜尋、完整電郵對話串、標籤及原生 **Gmail 草稿箱**，完全無需額外月費。
- **Coding Agent + Gmail API 的組合極具威力** —— 單靠 Gmail 本身只是一個收件箱；但將 Gmail API 與現代 Coding Agent（Antigravity、Claude Code、ChatGPT 或 Cursor）結合後，你一句日常語言指令就能直接轉化為完整的業務處理流程：自動閱讀對話、翻查本地 CRM 紀錄、按政策檢查改期或退款資格、執行本地腳本，並將可直接發送的回覆存進 Gmail 草稿箱。
- **零平台綁定，私隱安全由你話事** —— 你繼續沿用日常熟悉的 Gmail 介面，所有客戶數據保存在你自己電腦的本地數據庫，而且 Agent 只具草稿權限，沒有你批准絕不會向外寄出任何電郵。

---

## OPC 實例：CraftLab Workshop 線上工作坊

假設你經營 **CraftLab Online** —— 一間由你獨自營運的線上工作坊工作室。每天早上打開收件箱，客戶改期申請、退款查詢、發票要求和各種推廣電郵全部混在一起。

你不再需要花上一小時逐封翻找舊電郵和核對試算表，只需向 Agent 說一句：
> *「幫我檢查今早的收件箱，並準備好今天的客戶回覆草稿。」*

`gmail-opc-agent` 會自動為你處理以下工作：

1. **為客戶安排改期（兼顧 VIP 禮遇）**
   - 一位舊生 VIP 客戶發電郵希望將明天的工作坊改至下星期。
   - Agent 自動查閱她的 **CRM 檔案**（即使她今次改用公司電郵聯絡，也能識別出同一位客戶），確認其 VIP 身份及下期剩餘名額，按你的政策自動豁免臨時改期費，先給你預覽變更內容，並在 **Gmail 草稿箱**寫好親切得體的回覆。
   - 若指定日期已滿額，草稿更會自動列出最接近的可選場次供客戶挑選。

2. **安全處理退款與報銷**
   - 符合 14 天期限且在自動額度內的小額退款，會寫入本地待付款清單（絕不自動扣款或轉帳），同時準備好退款確認電郵草稿。
   - 超過限額的大額退款、已過期限的 VIP 特別申請，或 CRM 識別出的頻繁退款紀錄，都會**標記並升級交由你親自決定**，絕不擅自批准。

3. **以公平可驗證的幸運抽獎回饋忠實客戶**
   - 季度結束時，只需說一句：*「從過往學員中抽出 3 位幸運兒，送出免費工作坊名額。」*
   - 本地 CRM 會自動排除近期曾中獎或尚有爭議的帳戶，給予 VIP 客戶雙倍中籤權重，在你電腦上執行可重現、可驗證的公平抽獎，並為每位得獎者逐一擬好個人化恭賀電郵草稿。

4. **一個本地儀表板掌握所有資訊**
   - 用瀏覽器打開 `dashboard/index.html`，即可一站式查看 **每日簡報與草稿清單**、**待處理工單與退款排程**，以及可即時搜尋的 **Customer 360° 客戶檔案**（包含完整服務紀錄及你的私人備註）。

![CraftLab Online Dashboard: CRM + Customer Service](docs/images/dashboard_preview.jpg)

> **經營獨立 SaaS、個人顧問服務或小型電商？**
> 只需更換 `packs/` 資料夾內的一個業務配置包（`saas_starter`、`consulting_starter` 或 `ecommerce_starter`），完全無需修改核心程式碼。詳見 [docs/adapt_your_business.md](docs/adapt_your_business.md)。

---

## 輕鬆安裝與使用（交給 Coding Agent 自動幫你裝好！）

打開 **Antigravity、Claude Code、ChatGPT 或 Cursor**，複製並貼上這一句即可：

> **複製並貼上到你的 Coding Agent：**
> ```text
> Clone https://github.com/llcao/gmail-opc-agent and follow skills/setup-opc-agent/SKILL.md to install it for me, customize it for my business, connect my personal Gmail, and open my local CRM + Customer Service dashboard.
> ```

你的 Coding Agent 會自動幫你完成：
1. 下載（Clone）專案並安裝本地 Python 環境。
2. 用日常語言問你 3 個簡單問題（公司名稱、業務類型、退款／改期規則），為你建立專屬業務配置包。
3. 自動接駁 `gmail` 與 `opc` 兩個本地 MCP 工具。
4. 引導你在瀏覽器完成一次性的免費 Google OAuth 授權（嚴格僅限**讀取電郵 + 建立草稿** —— 詳見 [docs/gmail_oauth_setup.md](docs/gmail_oauth_setup.md)）。
5. 執行首次每日收件箱整理，並為你打開 `dashboard/index.html`。

### 日常使用 —— 直接與 Agent 對話即可
安裝完成後，你只需用日常語言即可打理客戶服務：

- *「幫我檢查今早的收件箱，準備好今天的客戶回覆草稿。」*
- *「幫這位客戶改期，先讓我預覽修改內容。」*
- *「檢查這封退款申請是否符合我們的政策和 CRM 紀錄。」*
- *「預覽一次季度幸運抽獎，抽出 3 位忠實客戶。」*

之後只需打開 Gmail **草稿箱** 檢視並點擊 **傳送**，或打開 `dashboard/index.html` 瀏覽你的 CRM 與待處理工單。

<details>
<summary><strong>偏好手動透過終端機安裝？（點擊展開）</strong></summary>

```bash
git clone https://github.com/llcao/gmail-opc-agent.git
cd gmail-opc-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 1. 將免費 Google Desktop OAuth 憑證存為 credentials.json（見 docs/gmail_oauth_setup.md）
python3 mcp_servers/gmail_mcp.py auth

# 2. 複製 config.example.json 為 config.json（設 "mode": "live"）並自訂 packs/workshop/business.json
# 3. 在你的 Coding Agent 中註冊 mcp_servers/gmail_mcp.py 及 mcp_servers/opc_ops_mcp.py（見 DESIGN.md）

# 4. 執行每日整理並打開本地三頁籤儀表板
python3 scripts/run_daily_briefing.py --mode live
open dashboard/index.html
```

</details>

---

## 實測說明

> **註：** 本專案使用 **Antigravity + Gemini Neon** 完成端對端開發及測試。文內展示的 CraftLab Workshop 案例與儀表板截圖均採用**模擬數據（simulated data）**（不含任何真實個人或客戶私隱資料）。同一套架構、僅限草稿的 Gmail MCP、Skills 工作流及本地 CRM 機制，均已在作者本人的真實電郵與日常業務問題上經過充分測試，運作穩定可靠。

## 延伸閱讀

- **[DESIGN.md](DESIGN.md)** —— 系統架構、MCP 工具規格、SQLite CRM 資料結構、Agent Skills 及客戶端設定範例。
- **[PRODUCT.md](PRODUCT.md)** —— 產品理念、一人公司適用場景、可切換業務配置包與發展路線圖。
- **[SECURITY.md](SECURITY.md)** —— 安全防護機制、僅限草稿的 Gmail 權限保證、Prompt Injection 防禦及私隱模型。
- **[docs/adapt_your_business.md](docs/adapt_your_business.md)** —— 10 分鐘快速將 CraftLab Online 改裝為 SaaS、顧問或電商業務。
- **[docs/gmail_oauth_setup.md](docs/gmail_oauth_setup.md)** —— 免費個人 Gmail OAuth 逐步設定教學。
