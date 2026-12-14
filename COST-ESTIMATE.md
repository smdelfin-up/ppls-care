# PPLS-CARE — Monthly Cost Estimate (Azure East Asia)

**Generated:** 2026-12-14 · **Region:** East Asia · **Pricing source:** Azure Retail Prices API (live, pay-as-you-go, no reservations)

## TL;DR

| Scenario | Monthly | Notes |
|---|---|---|
| **Idle / quiet month** (apps scale-to-zero, low traffic) | **~$45** | PostgreSQL + storage + minimal logs |
| **Moderate** (typical campus usage) | **~$90–120** | Light-to-moderate container activity |
| **Active-heavy** (2 vCPU always active, 5M requests) | **~$198** | Upper bound of current config |

**The single biggest cost driver is PostgreSQL B1MS compute ($20.88/mo) — it runs 24/7 regardless of traffic.** Container Apps are scale-to-zero, so they only cost when serving requests.

---

## Where the money goes (active-heavy month, ~$198)

| # | Service | Line item | Rate (East Asia) | Monthly |
|---|---|---|---|---|
| 1 | **PostgreSQL Flexible Server** | B1MS compute | $0.0286/hr × 730 | **$20.88** |
| 2 | | Storage (32 GB) | $0.15/GB-mo | $4.80 |
| 3 | | Backup (16 GB) | $0.095/GB-mo | $1.52 |
| 4 | **Container Apps** (3 apps) | Active vCPU (2 vCPU sustained) | $0.000024/sec | **$124.42** |
| 5 | | Idle vCPU (2 vCPU) | $0.000003/sec | $15.55 |
| 6 | | Requests (5M) | $0.4/1M | $2.00 |
| 7 | **Log Analytics** | Ingestion (5 GB) | $4.03/GB | **$20.15** |
| 8 | **APIM Consumption** | Calls (1M) | $0.0531/10K | $5.31 |
| 9 | **Storage** (blob) | Hot LRS (100 GB) | $0.024/GB-mo | $2.40 |
| 10 | **Event Grid** | Ops (1M) | $0.6/1M | $0.60 |
| 11 | **Key Vault** | Ops (100K) | $0.03/10K | $0.30 |
| 12 | **Functions** (Consumption) | Executions + GB-s | ~$0.2/1M + $0.000016/GB-s | ~$1–3 |
| | | **TOTAL** | | **~$198** |

---

## Cost breakdown by service (active-heavy)

```
PostgreSQL   $27.20  ████████████████░░░░░░░░░░░░  13.7%
ContainerApps $141.97 ████████████████████████████  71.6%
Log Analytics $20.15  █████░░░░░░░░░░░░░░░░░░░░░░  10.2%
APIM          $5.31   █░░░░░░░░░░░░░░░░░░░░░░░░░░   2.7%
Storage       $2.40   █░░░░░░░░░░░░░░░░░░░░░░░░░░   1.2%
Event Grid    $0.60   ░░░░░░░░░░░░░░░░░░░░░░░░░░░   0.3%
Key Vault     $0.30   ░░░░░░░░░░░░░░░░░░░░░░░░░░░   0.2%
Functions     ~$2     ░░░░░░░░░░░░░░░░░░░░░░░░░░░   1.0%
```

---

## Key findings

### 1. Container Apps dominate (71.6%) — but ONLY when active
All 3 apps (`ppls-admissions`, `ppls-billing`, `ppls-engagement`) are configured with **`minReplicas: 0, maxReplicas: 2`** and HTTP-based scaling (10 concurrent requests per replica). This is **scale-to-zero**, confirmed at runtime.

- **Consumption plan has no base fee** — you pay only for active/idle vCPU-seconds + requests.
- The $141.97 figure assumes 2 vCPU sustained 24/7. In reality, with scale-to-zero, a campus system that's mostly idle will cost far less.
- **Realistic idle month:** apps scale to 0 → Container Apps ≈ $0–5/mo.

### 2. PostgreSQL is the fixed floor ($27.20/mo)
The B1MS instance runs 24/7 regardless of traffic. This is your **minimum baseline cost** even if zero users touch the system.

### 3. Log Analytics is the #3 cost ($20.15/mo at 5 GB)
Ingestion at $4.03/GB is expensive. If you're ingesting more than ~5 GB/mo, this grows fast.

### 4. Everything else is noise (<$6/mo combined)
APIM, Storage, Event Grid, Key Vault, Functions are all under $6/mo each.

---

## Cost optimization recommendations

| Action | Savings | Effort |
|---|---|---|
| **Downsize PostgreSQL to B1ms → Burstable B1s or stop dev instance** | ~$10–20/mo | Low |
| **Reduce Log Analytics retention / use basic logs** | ~$10–15/mo | Low |
| **Confirm scale-to-zero is working** (it is) | Already optimal | — |
| **Use Azure Hybrid Benefit / reservations** for PostgreSQL | ~30–40% off compute | Medium |
| **Archive old blobs to Cool/Archive tier** | ~$1–2/mo | Low |

---

## Assumptions & limitations

- **Pricing:** Live Azure Retail Prices API, East Asia, pay-as-you-go, no reservations/hybrid benefit.
- **Hours:** 730 hrs/month (standard).
- **Traffic model:** "Active-heavy" assumes 2 vCPU sustained across 3 apps + 5M requests/mo. Actual cost depends heavily on real traffic.
- **Storage:** Assumed 100 GB hot blob storage across accounts.
- **Log Analytics:** Assumed 5 GB/mo ingestion.
- **Currency:** USD. East Asia pricing may differ from other regions.
- **No tax/VAT** applied (Philippines VAT not included).
- **Free tiers:** Not applied (e.g., first 50 GB storage free, Log Analytics 5 GB free/mo) — actual bill may be lower.

---

## How to verify against your actual bill

1. Go to **Azure Portal → Cost Management + Billing → Cost analysis**
2. Filter by **Resource group: `ppls-care-rg`** and **Meter category**
3. Compare against the table above
4. Use **Export** to get CSV for detailed breakdown

The Retail Prices API gives list prices; your actual bill may differ due to discounts, credits, or free tiers.