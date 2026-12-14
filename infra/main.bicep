// P-7.1 — Root module wiring for the PPLS-CARE Azure infrastructure.
//
// Build:  az bicep build --file infra/main.bicep
// Deploy: az deployment group create \
//           --resource-group <rg> \
//           --template-file infra/main.bicep \
//           --parameters infra/params/main.parameters.json
//
// Phase 7 modules land here as they are implemented:
//   P-7.2  ./modules/postgres.bicep
//   P-7.3  ./modules/containerapps.bicep
//   P-7.4  ./modules/eventgrid.bicep
//   P-7.5  ./modules/storage.bicep + ./modules/keyvault.bicep + ./modules/entra.bicep
//   P-7.6  ./modules/apimgmt.bicep + Static Web Apps (replaces the placeholder at infra/staticwebapp.bicep)
//
// Also deploys a single shared Log Analytics workspace (free-tier shape:
// PerGB2018, 7-day retention, capped daily ingest) and wires it into the
// P-7.3 managed environment for container logs.
//
// Deploy order for a full stack: network (always) -> eventgrid (P-7.4) ->
// postgres (P-7.2) -> containerapps (P-7.3, needs the topic endpoint + KV
// secrets from P-7.5). Bicep modules in one deployment are independent, so
// the toggles below keep each module deployable on its own.

@description('Deployment name prefix for all resources.')
param deploymentName string = 'ppls-care'

@description('Azure region for all resources.')
param location string = resourceGroup().location

@description('Address prefix for the VNet.')
param vnetAddressPrefix string = '10.1.0.0/16'

@description('Address prefix for the app subnet.')
param appSubnetPrefix string = '10.1.1.0/24'

@description('Address prefix for the data subnet.')
param dataSubnetPrefix string = '10.1.2.0/24'

@description('Set to true to deploy the PostgreSQL Flexible Server + database (P-7.2). Keep false until the Key Vault secrets exist (P-7.5).')
param deployPostgres bool = false

@description('PostgreSQL administrator login (required when deployPostgres is true).')
param pgAdminLogin string = 'ppls_admin'

@description('PostgreSQL administrator password (Key Vault secret at deploy time).')
@secure()
param pgAdminPassword string = ''

@description('Set to true to deploy the Container Apps environment + three service apps (P-7.3). Keep false until the Key Vault secrets exist (P-7.5).')
param deployContainerApps bool = false

@description('Set to true to deploy the Event Grid topic + two webhook subscriptions (P-7.4).')
param deployEventGrid bool = false

@description('Billing-svc webhook endpoint for the billing subscription. Empty = derived from the P-7.3 public FQDN when deployed in the same template.')
param billingEndpoint string = ''

@description('Engagement-svc webhook endpoint for the engagement subscription. Empty = derived from the P-7.3 public FQDN when deployed in the same template.')
param engagementEndpoint string = ''

@description('Set to true to deploy Blob Storage + Key Vault + the Entra External ID app (P-7.5).')
param deployStorageKeyVault bool = false

@description('Entra tenant id (the directory the P-7.5 External ID app registration lives in).')
param entraTenantId string = ''

@description('Client (application) id of the Entra External ID app. Empty = skip the Entra RBAC assignment (app not created yet).')
param entraAppClientId string = ''

@description('GHCR image repo prefix (e.g. ghcr.io/<owner>/ppls-care); images become <imageRepo>-<svc>:<imageTag>. Empty = unqualified image names.')
param imageRepo string = ''

@description('GHCR username for Container Apps registry pull (GitHub account/owner of the packages).')
param registryUsername string = ''

@description('Image tag for the three service images.')
param imageTag string = 'latest'

@description('Max replicas per Container App (min is always 0 — scale-to-zero).')
param caMaxReplicas int = 2

@description('Event Grid topic endpoint URL (set once P-7.4 creates the topic).')
param eventGridTopicEndpoint string = ''

@description('Comma-separated list of allowed CORS origins for the services.')
param corsOrigins string = '*'

@description('Container app name prefix (apps become <prefix>-<svc>; live apps use "ppls").')
param appNamePrefix string = 'ppls'

@description('GHCR token for Container Apps registry pull (secret; a PAT with read:packages — the built-in GITHUB_TOKEN expires with the workflow run). Empty = public images, no credentials.')
@secure()
param registryPassword string = ''

@description('Event Grid topic access key (secret).')
@secure()
param eventGridTopicKey string = ''

@description('Blob Storage connection string (secret).')
@secure()
param blobConnectionString string = ''

@description('Admissions-svc database URL (secret).')
@secure()
param admissionsDatabaseUrl string = ''

@description('Billing-svc database URL (secret).')
@secure()
param billingDatabaseUrl string = ''

@description('Engagement-svc database URL (secret).')
@secure()
param engagementDatabaseUrl string = ''

@description('Set to true to deploy the API Management gateway (P-7.6). Keep false until the P-7.3 Container Apps exist (the Consumption-SKU gateway routes to their PUBLIC FQDNs).')
param deployApiManagement bool = false

@description('Enable JWT validation in the gateway policy. Keep false until the P-7.5 External ID app exists.')
param enableJwtValidation bool = false

@description('Entra issuer for the gateway validate-jwt policy (e.g. https://login.microsoftonline.com/<tenant>/v2.0). Empty = policy skipped.')
param entraIssuer string = ''

@description('Expected JWT audience (aud). Must match the services JWT_AUDIENCE (ppls-care).')
param entraAudience string = 'ppls-care'

@description('Admissions-svc PUBLIC endpoint (Container Apps FQDN) for the gateway. Empty = derived from the P-7.3 public FQDN when deployed in the same template.')
param admissionsEndpoint string = ''

@description('Set to true to deploy the Azure Static Web App hosting frontend/ (P-7.6).')
param deployStaticWebApp bool = false

@description('GitHub repo full name (owner/repo) for the Static Web App source.')
param repoFullName string = 'ppls-care/ppls-care'

@description('Branch to deploy the Static Web App from.')
param branch string = 'main'

@description('Set to true to deploy the Consumption-plan Functions app with the InvoiceDue timer trigger (P-7.6).')
param deployInvoiceDueTimer bool = false

@description('InvoiceDue timer schedule (NCRONTAB, 6 fields). Default: every 30 minutes.')
param invoiceDueSchedule string = '0 */30 * * * *'

@description('Upcoming window (days) for the InvoiceDue scan.')
param invoiceDueUpcomingDays int = 30

module networkModule './modules/network.bicep' = {
  name: '${deploymentName}-network'
  params: {
    deploymentName: deploymentName
    location: location
    vnetAddressPrefix: vnetAddressPrefix
    appSubnetPrefix: appSubnetPrefix
    dataSubnetPrefix: dataSubnetPrefix
  }
}

// Single shared Log Analytics workspace (free-tier shape).
// PerGB2018 bills on ingest (with a free daily allowance); retention itself is
// not billed separately. PerGB2018 requires retentionInDays >= 30, so we use
// the 30-day minimum. workspaceCapping.dailyQuotaGb caps ingest at 1 GB/day
// (a runaway-log safety net; normal student-project traffic is far below it).
// Wired into the P-7.3 managed environment below via appLogsConfiguration.
resource logAnalyticsWorkspace 'Microsoft.OperationalInsights/workspaces@2022-10-01' = {
  name: '${deploymentName}-logs'
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    workspaceCapping: {
      dailyQuotaGb: 1
    }
  }
}

module postgresModule './modules/postgres.bicep' = if (deployPostgres) {
  name: '${deploymentName}-postgres'
  params: {
    deploymentName: deploymentName
    location: location
    adminLogin: pgAdminLogin
    adminPassword: pgAdminPassword
  }
}

module eventGridModule './modules/eventgrid.bicep' = if (deployEventGrid) {
  name: '${deploymentName}-eventgrid'
  params: {
    deploymentName: deploymentName
    location: location
    environmentName: '${deploymentName}-cae'
    billingEndpoint: billingEndpoint
    engagementEndpoint: engagementEndpoint
  }
}

module containerAppsModule './modules/containerapps.bicep' = if (deployContainerApps) {
  name: '${deploymentName}-containerapps'
  params: {
    deploymentName: deploymentName
    appNamePrefix: appNamePrefix
    location: location
    imageRepo: imageRepo
    registryUsername: registryUsername
    registryPassword: registryPassword
    logAnalyticsCustomerId: logAnalyticsWorkspace.properties.customerId
    logAnalyticsSharedKey: logAnalyticsWorkspace.listKeys().primarySharedKey
    imageTag: imageTag
    maxReplicas: caMaxReplicas
    eventGridTopicEndpoint: eventGridTopicEndpoint
    corsOrigins: corsOrigins
    eventGridTopicKey: eventGridTopicKey
    blobConnectionString: blobConnectionString
    admissionsDatabaseUrl: admissionsDatabaseUrl
    billingDatabaseUrl: billingDatabaseUrl
    engagementDatabaseUrl: engagementDatabaseUrl
  }
}

// APIM backend endpoints: prefer the P-7.3 public FQDN outputs when the
// Container Apps are deployed in the same template; otherwise fall back to
// the explicit params. BCP318 warnings are expected: containerAppsModule is
// conditional and the ternary is lazily evaluated at deploy time.
var apimAdmissionsEndpoint = deployContainerApps ? containerAppsModule.outputs.admissionsFqdn : admissionsEndpoint
var apimBillingEndpoint = deployContainerApps ? containerAppsModule.outputs.billingFqdn : billingEndpoint
var apimEngagementEndpoint = deployContainerApps ? containerAppsModule.outputs.engagementFqdn : engagementEndpoint

module storageModule './modules/storage.bicep' = if (deployStorageKeyVault) {
  name: '${deploymentName}-storage'
  params: {
    deploymentName: deploymentName
    location: location
  }
}

module keyVaultModule './modules/keyvault.bicep' = if (deployStorageKeyVault) {
  name: '${deploymentName}-keyvault'
  params: {
    deploymentName: deploymentName
    location: location
  }
}

module entraModule './modules/entra.bicep' = if (deployStorageKeyVault) {
  name: '${deploymentName}-entra'
  params: {
    deploymentName: deploymentName
    entraTenantId: entraTenantId
    entraAppClientId: entraAppClientId
  }
}

module apiManagementModule './modules/apimgw.bicep' = if (deployApiManagement) {
  name: '${deploymentName}-apimgw'
  params: {
    deploymentName: deploymentName
    location: location
    enableJwtValidation: enableJwtValidation
    entraIssuer: entraIssuer
    entraAudience: entraAudience
    corsOrigins: corsOrigins
    // Backend endpoints: the P-7.3 Container Apps PUBLIC FQDNs when the apps
    // are deployed in the same template (the Consumption SKU cannot reach
    // internal FQDNs), otherwise the explicit params (cd.parameters.json).
    admissionsEndpoint: apimAdmissionsEndpoint
    billingEndpoint: apimBillingEndpoint
    engagementEndpoint: apimEngagementEndpoint
  }
}

module staticWebAppModule './modules/staticwebapp.bicep' = if (deployStaticWebApp) {
  name: '${deploymentName}-staticwebapp'
  params: {
    deploymentName: deploymentName
    location: location
    repoFullName: repoFullName
    branch: branch
    apiBaseUrl: deployApiManagement ? apiManagementModule.outputs.gatewayUrl : ''
  }
}

module invoiceDueTimerModule './modules/invoice_due_timer.bicep' = if (deployInvoiceDueTimer) {
  name: '${deploymentName}-invoice-due-timer'
  params: {
    deploymentName: deploymentName
    location: location
    billingEndpoint: billingEndpoint
    schedule: invoiceDueSchedule
    entraAppClientId: entraAppClientId
    entraTenantId: entraTenantId
    upcomingDays: invoiceDueUpcomingDays
    keyVaultName: deployStorageKeyVault ? keyVaultModule.outputs.keyVaultName : ''
  }
}

output vnetId string = networkModule.outputs.vnetId
output vnetName string = networkModule.outputs.vnetName
output appSubnetId string = networkModule.outputs.appSubnetId
output dataSubnetId string = networkModule.outputs.dataSubnetId
output nsgId string = networkModule.outputs.nsgId

// BCP318 warnings on these ternaries are expected: the module is conditional
// on deployEventGrid, and the ternary is lazily evaluated at deploy time.
output eventGridTopicName string = deployEventGrid ? eventGridModule.outputs.topicName : ''
output eventGridTopicId string = deployEventGrid ? eventGridModule.outputs.topicId : ''
output billingSubscriptionEndpoint string = deployEventGrid ? eventGridModule.outputs.billingSubscriptionEndpoint : ''
output engagementSubscriptionEndpoint string = deployEventGrid ? eventGridModule.outputs.engagementSubscriptionEndpoint : ''

// BCP318 warnings on these ternaries are expected: the module is conditional
// on deployPostgres, and the ternary is lazily evaluated at deploy time.
output postgresServerFqdn string = deployPostgres ? postgresModule.outputs.serverFqdn : ''
output postgresDatabaseName string = deployPostgres ? postgresModule.outputs.databaseName : ''
output postgresServiceRoles array = deployPostgres ? postgresModule.outputs.serviceRoles : []

// BCP318 warnings on these ternaries are expected: the module is conditional
// on deployContainerApps, and the ternary is lazily evaluated at deploy time.
output containerAppsEnvironmentId string = deployContainerApps ? containerAppsModule.outputs.environmentId : ''
output containerAppsEnvironmentName string = deployContainerApps ? containerAppsModule.outputs.environmentName : ''
output containerAppNames array = deployContainerApps ? containerAppsModule.outputs.appNames : []
output admissionsFqdn string = deployContainerApps ? containerAppsModule.outputs.admissionsFqdn : ''
output billingFqdn string = deployContainerApps ? containerAppsModule.outputs.billingFqdn : ''
output engagementFqdn string = deployContainerApps ? containerAppsModule.outputs.engagementFqdn : ''

// BCP318 warnings on these ternaries are expected: the modules are conditional
// on deployStorageKeyVault, and the ternary is lazily evaluated at deploy time.
output storageAccountName string = deployStorageKeyVault ? storageModule.outputs.storageAccountName : ''
output storageAccountId string = deployStorageKeyVault ? storageModule.outputs.storageAccountId : ''
output blobEndpoint string = deployStorageKeyVault ? storageModule.outputs.blobEndpoint : ''
output keyVaultId string = deployStorageKeyVault ? keyVaultModule.outputs.keyVaultId : ''
output keyVaultName string = deployStorageKeyVault ? keyVaultModule.outputs.keyVaultName : ''
output keyVaultUri string = deployStorageKeyVault ? keyVaultModule.outputs.keyVaultUri : ''
output secretNames array = deployStorageKeyVault ? keyVaultModule.outputs.secretNames : []
output entraRoleClaims array = deployStorageKeyVault ? entraModule.outputs.roleClaims : []

// BCP318 warnings on these ternaries are expected: the module is conditional
// on deployApiManagement, and the ternary is lazily evaluated at deploy time.
output apimServiceName string = deployApiManagement ? apiManagementModule.outputs.apimServiceName : ''
output apimServiceId string = deployApiManagement ? apiManagementModule.outputs.apimServiceId : ''
output gatewayUrl string = deployApiManagement ? apiManagementModule.outputs.gatewayUrl : ''
output apimApiId string = deployApiManagement ? apiManagementModule.outputs.apiId : ''
output apimBackends array = deployApiManagement ? apiManagementModule.outputs.backends : []

// BCP318 warnings on these ternaries are expected: the module is conditional
// on deployStaticWebApp, and the ternary is lazily evaluated at deploy time.
output staticWebAppName string = deployStaticWebApp ? staticWebAppModule.outputs.staticWebAppName : ''
output staticWebAppDefaultDomain string = deployStaticWebApp ? staticWebAppModule.outputs.defaultDomain : ''

// BCP318 warnings on these ternaries are expected: the module is conditional
// on deployInvoiceDueTimer, and the ternary is lazily evaluated at deploy time.
output invoiceDueFunctionAppName string = deployInvoiceDueTimer ? invoiceDueTimerModule.outputs.functionAppName : ''
output invoiceDueFunctionAppId string = deployInvoiceDueTimer ? invoiceDueTimerModule.outputs.functionAppId : ''
output invoiceDueScheduleOutput string = deployInvoiceDueTimer ? invoiceDueTimerModule.outputs.schedule : ''
// The CD pipeline (P-8.3) writes this as main.py and zip-deploys it to the
// function app (Bicep cannot inline function source code).
output invoiceDueFunctionCode string = deployInvoiceDueTimer ? invoiceDueTimerModule.outputs.functionCode : ''

@description('Log Analytics workspace resource id.')
output logAnalyticsWorkspaceId string = logAnalyticsWorkspace.id

@description('Log Analytics workspace customer id (for az monitor log-analytics / KQL queries).')
output logAnalyticsCustomerId string = logAnalyticsWorkspace.properties.customerId
