**Story Title:** Anthropic’s Claude Desktop App Found Running Undisclosed "Umber Finch" Device-Checking Tool

**Concrete Facts:**
* **Who:** Anthropic engineers (including Addy Osmani) and LiteLoaderCC developers who reverse-engineered the Windows client.
* **What:** An undisclosed, encrypted device-inspection mechanism named "Umber Finch" embedded in the Claude Desktop app that collected extensive system and hardware data.
* **How much (Queries/Fields):** Offline examination of the Windows client revealed it could perform 153 system queries and generate a report containing 136 fields; live network traffic tests showed Anthropic's server requesting 26 checks (with 20 readable fields and an encrypted section).
* **How much (Activity check):** Measured activity by checking the number of keyboard and mouse events within a 5-second window (company claim: it did not read actual chats or individual keystrokes).
* **How much (Resale scale):** One Indonesia-based operator claimed to have opened 155 accounts in November to resell access at 2–4x the original subscription price.
* **When:** Findings were shared over a weekend and confirmed by Addy Osmani on December 27, 2026.
* **Why:** Anthropic company figures state the tool was part of a test conducted on some Claude Desktop accounts to identify account farms, unauthorized subscription resellers, and large-scale model distillation.
* **What happened next:** Anthropic has since disabled and removed the tool from its desktop app.

**India Angle:**
* India price/launch: not announced

Source: https://www.androidauthority.com/claude-desktop-hidden-device-scanner-removed-3750308/
Source: https://analyticsindiamag.com/ai-news/anthropic-engineer-admits-company-put-claudes-pc-detective-to-work