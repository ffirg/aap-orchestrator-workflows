# AAP Orchestrator Workflow Examples

Example workflows for AAP Orchestrator demonstrating various patterns and integrations.

## Workflows

### aap-certificate-checks.json

SSL certificate monitoring workflow for AAP platform. Discovers certificates, evaluates expiry status, and generates consolidated reports.

**Trigger:** Manual  
**Key Features:**
- Discovers all AAP certificates via job template
- Loops through each certificate for individual evaluation
- Classifies by status: expired, critical, warning, OK
- Generates consolidated report with action priorities (P1-P4)

**Parameters:**
- `aap_hostname` - AAP Gateway hostname (default: carmaap1.lan)
- `cert_warning_days` - Days until warning threshold (default: 30)
- `cert_critical_days` - Days until critical threshold (default: 14)

---

### blue-green-demo.json

Blue-green deployment with health checks and approval gates.

**Trigger:** Manual  
**Key Features:**
- Checks active environment (blue/green)
- Deploys to inactive environment
- Health check validation
- Approval gate before traffic switch
- Automatic notifications for success/failure/rejection

**Parameters:**
- `bg_version` - Version to deploy (e.g., v2.0.0)

**Flow:**
1. Check active environment → Calculate target
2. Deploy to target → Health check
3. If healthy → Approval gate → Switch traffic
4. Notify outcome

---

### eda-auto-remediation.json

AI-assisted incident remediation triggered by EDA website monitoring alerts.

**Trigger:** Manual (designed for EDA webhook integration)  
**Key Features:**
- Analyzes alert classification and severity
- AI decision node (Claude Sonnet) evaluates auto-remediation vs escalation
- Automatic remediation for high-confidence issues
- Approval gate for escalated issues
- Multiple notification paths based on outcome

**Parameters:**
- `alert_url` - URL that failed monitoring (required)
- `alert_status` - Alert status: down, degraded, etc. (required)
- `alert_error` - Error message from monitoring
- `alert_source` - Source of alert (default: eda)

**AI Decision Logic:**
- AUTO_REMEDIATE: High confidence, safe to fix automatically
- ESCALATE: Requires human review or too risky

---

### multi-region-deploy.json

Parallel multi-region deployment with webhook trigger.

**Trigger:** Webhook (`/multi-region-deploy`)  
**Key Features:**
- Switch node for region routing
- Parallel deployment when targeting all regions
- Converge node waits for all deployments to complete
- Single-region deployment option

**Parameters:**
- `version` - Version to deploy (required)
- `region` - Target: `us-east`, `eu-west`, or `all` (required)

**Flow:**
- `all` → Parallel deploy to US-East + EU-West → Converge → Notify
- `us-east` → Deploy US-East only → Notify
- `eu-west` → Deploy EU-West only → Notify
- Invalid → Error notification

## Node Types Demonstrated

| Type | Used In |
|------|---------|
| `aap_job_template` | All workflows |
| `script` (Python) | All workflows |
| `loop` | Certificate checks |
| `condition` | Blue-green, EDA remediation |
| `approval` | Blue-green, EDA remediation |
| `switch` | Multi-region |
| `converge` | Multi-region |
| `agentic` (AI) | EDA remediation |

## Schema Version

All workflows use schema version `2.0.0`.
