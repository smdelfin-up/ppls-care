// P-7.6 — Azure API Management gateway (the single public API entry point).
//
// Creates:
//   - APIM service `<prefix>-apim` (Developer_1 SKU by default). When
//     `appSubnetId` is set (the P-7.1 app subnet), the service gets VNet
//     integration (Delegated) so the gateway can reach the P-7.3 Container
//     Apps internal FQDNs (`<app>.<prefix>-cae.internal`).
//   - One API `<prefix>-api` served at the gateway root, with an inline
//     inbound policy:
//       * CORS for the frontend origin (P-7.6 Static Web App)
//       * rate limit: 10 requests/minute per client IP on
//         /v1/admissions/inquiries (public intake, QA-01)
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

@description('APIM SKU name (Developer tier for this project). Must be the bare tier name — the live service reports sku.name "Developer"; the legacy "Developer_1" form is rejected by ARM ("Invalid sku type").')
param skuName string = 'Developer'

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

@description('Admissions-svc internal endpoint. Empty = <prefix>-admissions.<prefix>-cae.internal (P-7.3 internal FQDN).')
param admissionsEndpoint string = ''

@description('Billing-svc internal endpoint. Empty = <prefix>-billing.<prefix>-cae.internal (P-7.3 internal FQDN).')
param billingEndpoint string = ''

@description('Engagement-svc internal endpoint. Empty = <prefix>-engagement.<prefix>-cae.internal (P-7.3 internal FQDN).')
param engagementEndpoint string = ''

@description('P-7.1 app subnet resource id for APIM VNet integration (Delegated). Empty = no VNet integration (backends unreachable).')
param appSubnetId string = ''

var admissionsUrl = admissionsEndpoint == '' ? 'https://${deploymentName}-admissions.${deploymentName}-cae.internal' : admissionsEndpoint
var billingUrl = billingEndpoint == '' ? 'https://${deploymentName}-billing.${deploymentName}-cae.internal' : billingEndpoint
var engagementUrl = engagementEndpoint == '' ? 'https://${deploymentName}-engagement.${deploymentName}-cae.internal' : engagementEndpoint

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
    <choose>
      <when condition="@(context.Request.OriginalUrl.Path.StartsWith(&quot;/v1/admissions/inquiries&quot;))">
        <rate-limit-by-key calls="10" renewal-period="60" counter-key="@(context.Request.IpAddress)" />
      </when>
    </choose>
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
  sku: {
    name: skuName
    capacity: 1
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
    // VNet integration is not used here — the backends are public Container
    // Apps FQDNs (appSubnetId stays empty for this deployment).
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

output apimServiceName string = apim.name
output apimServiceId string = apim.id
output gatewayUrl string = 'https://${deploymentName}-apim.${location}.azure-api.net'
output apiId string = api.id
output apiName string = api.name
output backends array = [
  { name: 'admissions', url: admissionsUrl }
  { name: 'billing', url: billingUrl }
  { name: 'engagement', url: engagementUrl }
]

