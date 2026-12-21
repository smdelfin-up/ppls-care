// P-7.6 — Azure API Management gateway (the single public API entry point).
//
// Creates:
//   - APIM service `<prefix>-apim` (Consumption SKU by default — free tier:
//     pay-per-call, $0 at idle). Consumption does NOT support VNet
//     integration, so the backends are the PUBLIC P-7.3 Container Apps
//     FQDNs (`<app>.<cae-domain>.azurecontainerapps.io`, external ingress on
//     port 8000) passed via the *Endpoint params.
//   - One API `<prefix>-api` served at the gateway root, with an inline
//     inbound policy:
//       * CORS for the frontend origin (P-7.6 Static Web App)
//       * (per-IP rate-limit-by-key on /v1/admissions/inquiries omitted: the
//         Consumption SKU rejects that policy — see the inbound-policy note)
//       * conditional validate-jwt (Entra External ID via openid-config)
//         + `roles` claim -> x-ms-client-Principal-Roles header
//       * path-based routing to the three P-7.3 backends:
//         /v1/admissions/*  -> admissions-svc
//         /v1/billing/*     -> billing-svc
//         /v1/engagement/*  -> engagement-svc
//   - Three backends (admissions/billing/engagement) declared for
//     management/monitoring.
//
// JWT validation is OFF by default (`enableJwtValidation=false`): the P-7.5
// External ID app (issuer/audience) does not exist yet. The backend services
// always re-decode the JWT and enforce the role matrix
// (`ppls_core.dependencies.get_current_user` + `require_role`); APIM's
// validate-jwt is the fail-fast signature check upstream, and the
// Authorization header is forwarded to the backend as-is
// (`consume-forwards-headers-before-validation="false"`).
//
// Build: az bicep build --file infra/modules/apimgw.bicep

@description('Deployment name prefix (APIM service becomes <prefix>-apim).')
param deploymentName string = 'ppls-care'

@description('Azure region for the APIM service.')
param location string = resourceGroup().location

@description('APIM SKU name. Free-tier default: Consumption (pay-per-call, no idle cost). Consumption uses capacity 0 and does not support VNet integration — backends must be public endpoints.')
param skuName string = 'Consumption'

@description('Publisher email (required by APIM).')
param publisherEmail string = 'ppls-care-it@example.edu.ph'

@description('Enable JWT validation in the gateway policy. Keep false until the P-7.5 External ID app exists.')
param enableJwtValidation bool = false

@description('Entra issuer for validate-jwt (e.g. https://login.microsoftonline.com/<tenant>/v2.0). The openid-config URL is <issuer>/.well-known/openid-configuration.')
param entraIssuer string = ''

@description('Expected JWT audience (aud). Must match the services JWT_AUDIENCE (ppls-care).')
param entraAudience string = 'ppls-care'

@description('Comma-separated list of allowed CORS origins for the frontend. * = any origin.')
param corsOrigins string = '*'

@description('Admissions-svc PUBLIC endpoint (Container Apps FQDN, e.g. https://<app>.<cae-domain>.azurecontainerapps.io). Required — the Consumption SKU cannot reach internal FQDNs.')
param admissionsEndpoint string

@description('Billing-svc PUBLIC endpoint (Container Apps FQDN). Required — the Consumption SKU cannot reach internal FQDNs.')
param billingEndpoint string

@description('Engagement-svc PUBLIC endpoint (Container Apps FQDN). Required — the Consumption SKU cannot reach internal FQDNs.')
param engagementEndpoint string

// Consumption SKU => no VNet integration; the backends are the public
// Container Apps FQDNs passed in via the endpoint params (main.bicep wires
// them from the P-7.3 module outputs when the apps are deployed in the same
// template, or from cd.parameters.json otherwise).
// The *Endpoint params may be bare FQDNs (the P-7.3 module outputs return
// ingress.fqdn WITHOUT a scheme) or full URLs; normalize to https:// so the
// APIM backend `url` and the set-backend-service base-url are valid absolute
// URLs (Consumption rejects scheme-less values).
var admissionsUrl = startsWith(admissionsEndpoint, 'http') ? admissionsEndpoint : 'https://${admissionsEndpoint}'
var billingUrl = startsWith(billingEndpoint, 'http') ? billingEndpoint : 'https://${billingEndpoint}'
var engagementUrl = startsWith(engagementEndpoint, 'http') ? engagementEndpoint : 'https://${engagementEndpoint}'

// CORS <origin> element from the corsOrigins param (* = any origin).
var allowedOriginsXml = format('<origin>{0}</origin>', corsOrigins)

// validate-jwt + roles-claim header, included only when JWT validation is
// enabled and the issuer is known (the P-7.5 External ID app exists).
var jwtPolicyXml = enableJwtValidation && entraIssuer != ''
  ? format(
    '<validate-jwt header-name="Authorization" clock-skew-in-seconds="300" consume-forwards-headers-before-validation="false" fail-on-open-id-configuration-error="true">\n      <openid-config url="{0}/.well-known/openid-configuration" />\n      {1}</validate-jwt>',
    entraIssuer,
    entraAudience != '' ? format('<required-claim name="aud" value="{0}" />', entraAudience) : ''
  )
  : ''

var roleHeaderXml = enableJwtValidation && entraIssuer != ''
  ? '<set-header name="x-ms-client-Principal-Roles" exists-action="override">\n      <value>@(context.Request.Caller == null ? "" : (context.Request.Caller.Claims.FirstOrDefault(c => c.Type == "roles") == null ? "" : context.Request.Caller.Claims.FirstOrDefault(c => c.Type == "roles").Value))</value>\n    </set-header>'
  : ''

// NOTE: Bicep does NOT interpolate ${...} inside ''' multi-line strings, so
// this template uses format() with positional placeholders instead.
//
// The <cors> policy MUST declare <allowed-methods>. Without it APIM only allows
// GET/POST and answers browser preflight (OPTIONS) requests — including GET
// preflights — with an empty 200 and NO CORS headers, which the browser rejects
// as "Failed to fetch" (the dashboard then renders blank). The frontend uses
// PATCH (lead-status transitions, payment verification, feedback replies), so
// the method list must cover them. preflight-result-max-age caches the preflight
// for 10 minutes. Do not remove <allowed-methods>.
var policyXml = format('''
<policies>
  <inbound>
    <base />
    <cors allow-credentials="false">
      <allowed-origins>
{0}
      </allowed-origins>
      <allowed-methods preflight-result-max-age="600">
        <method>GET</method>
        <method>POST</method>
        <method>PUT</method>
        <method>PATCH</method>
        <method>DELETE</method>
        <method>HEAD</method>
        <method>OPTIONS</method>
      </allowed-methods>
      <allowed-headers>
        <header>content-type</header>
        <header>authorization</header>
      </allowed-headers>
      <expose-headers>
        <header>content-length</header>
      </expose-headers>
    </cors>
    <!-- rate-limit-by-key is NOT supported on the Consumption SKU (APIM rejects
         it: "Policy is not allowed in 'Consumption' sku"), so the per-IP throttle
         on /v1/admissions/inquiries is omitted here. Enforce it at the service
         layer, or move the gateway to a paid SKU to re-enable it. -->
{1}
{2}
    <!-- Path-based routing: the backends serve the full /v1/<svc>/... paths
         (FastAPI APIRouter prefixes), so set-backend-service only swaps the
         host and the original path + query are forwarded unchanged.
         NOTE: match on OriginalUrl.Path — it always carries the leading
         slash. Url.Path drops it when the API is served at the gateway
         root, so StartsWith("/v1/...") would never match and every route
         would fall through to a 500. The <otherwise> makes any future
         fall-through a diagnosable 404 instead of a silent 500. -->
    <choose>
      <when condition="@(context.Request.OriginalUrl.Path.StartsWith(&quot;/v1/admissions&quot;))">
        <set-backend-service base-url="{3}" />
      </when>
      <when condition="@(context.Request.OriginalUrl.Path.StartsWith(&quot;/v1/billing&quot;))">
        <set-backend-service base-url="{4}" />
      </when>
      <when condition="@(context.Request.OriginalUrl.Path.StartsWith(&quot;/v1/engagement&quot;))">
        <set-backend-service base-url="{5}" />
      </when>
      <otherwise>
        <return-response>
          <set-status code="404" reason="NoRouteConfigured" />
        </return-response>
      </otherwise>
    </choose>
  </inbound>
</policies>
''', allowedOriginsXml, jwtPolicyXml, roleHeaderXml, admissionsUrl, billingUrl, engagementUrl)

resource apim 'Microsoft.ApiManagement/service@2024-05-01' = {
  name: '${deploymentName}-apim'
  location: location
  // Required by ARM (missing sku => "InvalidParameters: skuproperties").
  // Consumption SKU uses capacity 0 (pay-per-call; no dedicated units).
  sku: {
    name: skuName
    capacity: skuName == 'Consumption' ? 0 : 1
  }
  tags: {
    service: 'ppls-care'
    phase: 'P-7.6'
  }
  properties: {
    publisherName: 'PPLS-CARE'
    publisherEmail: publisherEmail
    // NOTE: gatewayUrl is auto-assigned by the platform (read-only in
    // 2024-05-01); subscriptionKeyName/enableClientCertificate/virtualNetworkType/
    // subnetId are not valid properties on this API version and were removed.
    // VNet integration is not used (and not supported on the Consumption
    // SKU) — the backends are public Container Apps FQDNs.
  }
}

resource admissionsBackend 'Microsoft.ApiManagement/service/backends@2024-05-01' = {
  name: 'admissions'
  parent: apim
  properties: {
    protocol: 'http'
    url: admissionsUrl
  }
}

resource billingBackend 'Microsoft.ApiManagement/service/backends@2024-05-01' = {
  name: 'billing'
  parent: apim
  properties: {
    protocol: 'http'
    url: billingUrl
  }
}

resource engagementBackend 'Microsoft.ApiManagement/service/backends@2024-05-01' = {
  name: 'engagement'
  parent: apim
  properties: {
    protocol: 'http'
    url: engagementUrl
  }
}

resource api 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  name: '${deploymentName}-api'
  parent: apim
  properties: {
    displayName: 'PPLS-CARE Unified Gateway API'
    description: 'Single public entry point; path-based routing to the three P-7.3 services (see openapi/gateway.yaml).'
    // Empty path = served at the gateway root, so /v1/* hits this API.
    path: ''
    // Required on 2024-05-01 ("API must define at least one supported protocol").
    protocols: [
      'https'
    ]
    // The dev-token design (TESTER_GUIDE / Deviations #1-#2) has no Entra or
    // subscription gate: callers send only `Authorization: Bearer <dev-jwt>`
    // and the services enforce the role matrix. The APIM default (true) would
    // 401 every frontend call with "missing subscription key", so it is
    // pinned false here (D-5.3). Flip to true once Entra External ID exists.
    subscriptionRequired: false
  }
}

resource apiPolicy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = {
  name: 'policy'
  parent: api
  properties: {
    format: 'xml'
    value: policyXml
  }
}

// ---------------------------------------------------------------------------
// API operations (IaC-managed) — the gateway's published surface.
//
// APIM routes requests by API path + the API-level inbound policy above, so an
// operation is NOT a routing gate (a request to a path with no registered
// operation still reaches the backend via set-backend-service). Operations ARE
// the API's documented surface (developer portal + any operation-level policy)
// and are declared here so a redeploy from IaC reproduces them instead of
// silently dropping them. This list mirrors openapi/gateway.yaml — the full
// backend surface (23 operations across the three services).
//
// ARM requires every {placeholder} in a urlTemplate to have a matching
// templateParameters entry ("All template parameters used in the UriTemplate
// must be defined in the Operation, and vice-versa"), so the parameterized
// routes below declare them explicitly.
// ---------------------------------------------------------------------------

// --- admissions-svc ---
resource opCreateInquiry 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'createInquiry'
  parent: api
  properties: {
    displayName: 'Create Inquiry'
    method: 'POST'
    urlTemplate: '/v1/admissions/inquiries'
    description: 'Public intake form submission (rate-limited 10/min per IP).'
  }
}

resource opListLeads 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'listLeads'
  parent: api
  properties: {
    displayName: 'List Leads'
    method: 'GET'
    urlTemplate: '/v1/admissions/leads'
    description: 'Lead pipeline listing (Principal/Admin/Teacher).'
  }
}

resource opTransitionLeadStatus 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'transitionLeadStatus'
  parent: api
  properties: {
    displayName: 'Transition Lead Status'
    method: 'PATCH'
    urlTemplate: '/v1/admissions/leads/{leadId}/status'
    description: 'Lead status transition (Principal/Admin).'
    templateParameters: [
      {
        name: 'leadId'
        type: 'string'
      }
    ]
  }
}

resource opEnrollLead 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'enrollLead'
  parent: api
  properties: {
    displayName: 'Enroll Lead'
    method: 'POST'
    urlTemplate: '/v1/admissions/leads/{leadId}/enroll'
    description: 'Lead-to-student enrollment (Principal/Admin).'
    templateParameters: [
      {
        name: 'leadId'
        type: 'string'
      }
    ]
  }
}

resource opListStudentBios 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'list-student-bios'
  parent: api
  properties: {
    displayName: 'List Student Bios'
    method: 'GET'
    urlTemplate: '/v1/admissions/students'
    description: 'Student roster; staff see all, parents see own children.'
  }
}

resource opListGuardians 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'list-guardians'
  parent: api
  properties: {
    displayName: 'List Guardians'
    method: 'GET'
    urlTemplate: '/v1/admissions/guardians'
    description: 'Guardian roster; staff see all, parents see own record.'
  }
}

resource opGetDocSasUrl 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'getDocSasUrl'
  parent: api
  properties: {
    displayName: 'Get Doc SAS URL'
    method: 'GET'
    urlTemplate: '/v1/admissions/docs/{docId}/sas'
    description: 'Time-boxed SAS URL for a stored document.'
    templateParameters: [
      {
        name: 'docId'
        type: 'string'
      }
    ]
  }
}

resource opGetStudentPhotos 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'getStudentPhotos'
  parent: api
  properties: {
    displayName: 'Get Student Photos'
    method: 'GET'
    urlTemplate: '/v1/admissions/students/{studentId}/photos'
    description: 'Read-only SAS URLs (~1 h) for a student headshot + full-body photo.'
    templateParameters: [
      {
        name: 'studentId'
        type: 'string'
      }
    ]
  }
}

resource opUploadStudentPhoto 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'uploadStudentPhoto'
  parent: api
  properties: {
    displayName: 'Upload Student Photo'
    method: 'POST'
    urlTemplate: '/v1/admissions/students/{studentId}/photos'
    description: 'Staff upload/replace of a student photo (jpeg/png/webp, max 5 MB).'
    templateParameters: [
      {
        name: 'studentId'
        type: 'string'
      }
    ]
  }
}

// --- billing-svc ---
resource opGetLedger 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'getLedger'
  parent: api
  properties: {
    displayName: 'Get Ledger'
    method: 'GET'
    urlTemplate: '/v1/billing/ledgers/{studentId}'
    description: 'Student ledger: installments, discounts, balance, status.'
    templateParameters: [
      {
        name: 'studentId'
        type: 'string'
      }
    ]
  }
}

resource opListLedgerStudents 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'listLedgerStudents'
  parent: api
  properties: {
    displayName: 'List Ledger Students'
    method: 'GET'
    urlTemplate: '/v1/billing/ledgers/students'
    description: 'My Ledger roster; staff see all students, parents own children.'
  }
}

resource opGetMyLedgers 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'getMyLedgers'
  parent: api
  properties: {
    displayName: 'Get My Ledgers'
    method: 'GET'
    urlTemplate: '/v1/billing/ledgers/me'
    description: 'Parent own child ledger(s), resolved from JWT oid.'
  }
}

resource opListPayments 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'listPayments'
  parent: api
  properties: {
    displayName: 'List Payments'
    method: 'GET'
    urlTemplate: '/v1/billing/payments'
    description: 'Payment listing for the verification workflow.'
  }
}

resource opSubmitProof 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'submitProof'
  parent: api
  properties: {
    displayName: 'Submit Proof'
    method: 'POST'
    urlTemplate: '/v1/billing/payments/proof'
    description: 'Enrolled Parent proof-of-payment upload.'
  }
}

resource opVerifyPayment 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'verifyPayment'
  parent: api
  properties: {
    displayName: 'Verify Payment'
    method: 'PATCH'
    urlTemplate: '/v1/billing/payments/{paymentId}/verify'
    description: 'Principal/Admin payment verification (moves the balance).'
    templateParameters: [
      {
        name: 'paymentId'
        type: 'string'
      }
    ]
  }
}

resource opUploadReceiptPhoto 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'uploadReceiptPhoto'
  parent: api
  properties: {
    displayName: 'Upload Receipt Photo'
    method: 'POST'
    urlTemplate: '/v1/billing/payments/{paymentId}/receipt'
    description: 'Staff upload of the BIR paper receipt photo (jpeg/png/webp, max 5 MB).'
    templateParameters: [
      {
        name: 'paymentId'
        type: 'string'
      }
    ]
  }
}

resource opGetReceiptPhoto 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'getReceiptPhoto'
  parent: api
  properties: {
    displayName: 'Get Receipt Photo'
    method: 'GET'
    urlTemplate: '/v1/billing/payments/{paymentId}/receipt'
    description: 'Read-only SAS URL (~1 h) for the payment receipt photo.'
    templateParameters: [
      {
        name: 'paymentId'
        type: 'string'
      }
    ]
  }
}

resource opGetCashFlow 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'getCashFlow'
  parent: api
  properties: {
    displayName: 'Get Cash Flow'
    method: 'GET'
    urlTemplate: '/v1/billing/cashflow'
    description: 'Verified collections minus expenses over a date window.'
  }
}

// --- engagement-svc ---
resource opListAnnouncements 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'listAnnouncements'
  parent: api
  properties: {
    displayName: 'List Announcements'
    method: 'GET'
    urlTemplate: '/v1/engagement/announcements'
    description: 'Announcements; parents scoped by student level.'
  }
}

resource opPublishAnnouncement 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'publishAnnouncement'
  parent: api
  properties: {
    displayName: 'Publish Announcement'
    method: 'POST'
    urlTemplate: '/v1/engagement/announcements'
    description: 'Staff announcement publication.'
  }
}

resource opListFeedback 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'listFeedback'
  parent: api
  properties: {
    displayName: 'List Feedback'
    method: 'GET'
    urlTemplate: '/v1/engagement/feedback'
    description: 'Parent feedback listing.'
  }
}

resource opSubmitFeedback 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'submitFeedback'
  parent: api
  properties: {
    displayName: 'Submit Feedback'
    method: 'POST'
    urlTemplate: '/v1/engagement/feedback'
    description: 'Enrolled Parent feedback submission.'
  }
}

resource opReplyFeedback 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  name: 'replyFeedback'
  parent: api
  properties: {
    displayName: 'Reply Feedback'
    method: 'PATCH'
    urlTemplate: '/v1/engagement/feedback/{feedbackId}'
    description: 'Staff reply to parent feedback.'
    templateParameters: [
      {
        name: 'feedbackId'
        type: 'string'
      }
    ]
  }
}

output apimServiceName string = apim.name
output apimServiceId string = apim.id
// The platform assigns the gateway URL as https://<name>.azure-api.net (no
// region segment); verified against `az apim show` gatewayUrl.
output gatewayUrl string = 'https://${deploymentName}-apim.azure-api.net'
output apiId string = api.id
output apiName string = api.name
output backends array = [
  { name: 'admissions', url: admissionsUrl }
  { name: 'billing', url: billingUrl }
  { name: 'engagement', url: engagementUrl }
]

