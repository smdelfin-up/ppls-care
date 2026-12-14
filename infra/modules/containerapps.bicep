// P-7.3 — Container Apps environment + three service apps.
//
// Aligned with the live `ppls-*` container apps already running in ppls-care-rg
// so the CD pipeline UPDATES them instead of creating a parallel `ppls-care-*`
// set:
//   - Environment `<deploymentName>-cae` (= ppls-care-cae, unchanged).
//   - Apps `<appNamePrefix>-<svc>` (= ppls-admissions / ppls-billing /
//     ppls-engagement), external ingress on port 8000, GHCR registry pull via
//     passwordSecretRef, 0.25 cpu / 0.5Gi, scale-to-zero (minReplicas 0 =
//     $0 when idle).
//
// Secrets are supplied inline by the CD pipeline (GitHub Actions secrets ->
// cd.yml -> az deployment parameters) to match the live apps' inline env. The
// CD pipeline must provide: admissionsDatabaseUrl, billingDatabaseUrl,
// engagementDatabaseUrl, eventGridTopicKey, blobConnectionString,
// registryPassword (a GHCR PAT with read:packages or write:packages — the built-in
// GITHUB_TOKEN expires with the run, so it cannot be used for pulls).
//
// Registry: GitHub Container Registry (free; replaces the paid ACR Basic
// instances). Images use the two-segment GHCR path
// `<imageRepo>-<svc>:<imageTag>` (e.g. ghcr.io/<owner>/ppls-care-admissions:latest).
//
// Logging: when `logAnalyticsCustomerId` is set (main.bicep wires the single
// shared Log Analytics workspace), the environment forwards container logs to
// it via appLogsConfiguration.
//
// Build: az bicep build --file infra/modules/containerapps.bicep

@description('Deployment name prefix (environment becomes <prefix>-cae).')
param deploymentName string = 'ppls-care'

@description('Container app name prefix (apps become <prefix>-<svc>).')
param appNamePrefix string = 'ppls'

@description('Azure region for the environment and apps.')
param location string = resourceGroup().location

@description('GHCR image repo prefix (e.g. ghcr.io/<owner>/ppls-care); images become <imageRepo>-<svc>:<imageTag>. Empty = unqualified image names.')
param imageRepo string = ''

@description('GHCR username for registry pull (the GitHub account/owner that owns the packages).')
param registryUsername string = ''

@description('Image tag for all three service images.')
param imageTag string = 'latest'

@description('Max replicas per app (min is always 0 — scale-to-zero).')
param maxReplicas int = 2

@description('CPU per container (string; live apps use 0.25).')
param cpu string = '0.25'

@description('Memory per container (live apps use 0.5Gi).')
param memory string = '0.5Gi'

@description('Event Grid topic endpoint URL (set once P-7.4 creates the topic).')
param eventGridTopicEndpoint string = ''

@description('Expected JWT audience claim.')
param jwtAudience string = 'ppls-care'

@description('Comma-separated list of allowed CORS origins.')
param corsOrigins string = '*'

@description('GHCR token for registry pull (secret; a PAT with read:packages or write:packages — NOT the short-lived built-in GITHUB_TOKEN). Empty = no registry credentials (public images).')
@secure()
param registryPassword string = ''

@description('Log Analytics workspace customer id (single shared workspace from main.bicep). Empty = no log forwarding.')
param logAnalyticsCustomerId string = ''

@description('Log Analytics workspace primary shared key (secret).')
@secure()
param logAnalyticsSharedKey string = ''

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

var environmentName = '${deploymentName}-cae'

// Registry host derived from the image repo (ghcr.io/<owner>/<repo> -> ghcr.io).
var registryServer = imageRepo == '' ? '' : split(imageRepo, '/')[0]

// Two-segment GHCR paths: <imageRepo>-<svc> (e.g. ghcr.io/<owner>/ppls-care-admissions).
var admissionsImage = imageRepo == '' ? '${appNamePrefix}-admissions:${imageTag}' : '${imageRepo}-admissions:${imageTag}'
var billingImage = imageRepo == '' ? '${appNamePrefix}-billing:${imageTag}' : '${imageRepo}-billing:${imageTag}'
var engagementImage = imageRepo == '' ? '${appNamePrefix}-engagement:${imageTag}' : '${imageRepo}-engagement:${imageTag}'

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: environmentName
  location: location
  // Forward container logs to the single shared Log Analytics workspace when
  // main.bicep provides its customer id + key (free-tier: retention 7d, capped
  // daily ingest). Empty customer id = no forwarding (default platform logging).
  properties: logAnalyticsCustomerId == '' ? {} : {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalyticsCustomerId
        sharedKey: logAnalyticsSharedKey
      }
    }
  }
}

resource admissionsApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${appNamePrefix}-admissions'
  location: location
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      ingress: {
        external: true
        targetPort: 8000
      }
      registries: registryPassword == '' ? [] : [
        {
          server: registryServer
          username: registryUsername
          passwordSecretRef: '${appNamePrefix}-admissions-ghcr'
        }
      ]
      secrets: registryPassword == '' ? [] : [
        {
          name: '${appNamePrefix}-admissions-ghcr'
          value: registryPassword
        }
      ]
    }
    template: {
      containers: [
        {
          name: '${appNamePrefix}-admissions'
          image: admissionsImage
          env: [
            { name: 'DATABASE_URL', value: admissionsDatabaseUrl }
            { name: 'EVENTGRID_TOPIC_ENDPOINT', value: eventGridTopicEndpoint }
            { name: 'EVENTGRID_TOPIC_KEY', value: eventGridTopicKey }
            { name: 'BLOB_CONNECTION_STRING', value: blobConnectionString }
            { name: 'JWT_AUDIENCE', value: jwtAudience }
            { name: 'CORS_ORIGINS', value: corsOrigins }
          ]
          resources: {
            cpu: any(cpu)
            memory: memory
          }
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: maxReplicas
      }
    }
  }
}

resource billingApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${appNamePrefix}-billing'
  location: location
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      ingress: {
        external: true
        targetPort: 8000
      }
      registries: registryPassword == '' ? [] : [
        {
          server: registryServer
          username: registryUsername
          passwordSecretRef: '${appNamePrefix}-billing-ghcr'
        }
      ]
      secrets: registryPassword == '' ? [] : [
        {
          name: '${appNamePrefix}-billing-ghcr'
          value: registryPassword
        }
      ]
    }
    template: {
      containers: [
        {
          name: '${appNamePrefix}-billing'
          image: billingImage
          env: [
            { name: 'DATABASE_URL', value: billingDatabaseUrl }
            { name: 'EVENTGRID_TOPIC_ENDPOINT', value: eventGridTopicEndpoint }
            { name: 'EVENTGRID_TOPIC_KEY', value: eventGridTopicKey }
            { name: 'BLOB_CONNECTION_STRING', value: blobConnectionString }
            { name: 'JWT_AUDIENCE', value: jwtAudience }
            { name: 'CORS_ORIGINS', value: corsOrigins }
          ]
          resources: {
            cpu: any(cpu)
            memory: memory
          }
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: maxReplicas
      }
    }
  }
}

resource engagementApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${appNamePrefix}-engagement'
  location: location
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      ingress: {
        external: true
        targetPort: 8000
      }
      registries: registryPassword == '' ? [] : [
        {
          server: registryServer
          username: registryUsername
          passwordSecretRef: '${appNamePrefix}-engagement-ghcr'
        }
      ]
      secrets: registryPassword == '' ? [] : [
        {
          name: '${appNamePrefix}-engagement-ghcr'
          value: registryPassword
        }
      ]
    }
    template: {
      containers: [
        {
          name: '${appNamePrefix}-engagement'
          image: engagementImage
          env: [
            { name: 'DATABASE_URL', value: engagementDatabaseUrl }
            { name: 'EVENTGRID_TOPIC_ENDPOINT', value: eventGridTopicEndpoint }
            { name: 'EVENTGRID_TOPIC_KEY', value: eventGridTopicKey }
            { name: 'BLOB_CONNECTION_STRING', value: blobConnectionString }
            { name: 'JWT_AUDIENCE', value: jwtAudience }
            { name: 'CORS_ORIGINS', value: corsOrigins }
          ]
          resources: {
            cpu: any(cpu)
            memory: memory
          }
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: maxReplicas
      }
    }
  }
}

output environmentId string = environment.id
output environmentName string = environmentName
output appNames array = [
  admissionsApp.name
  billingApp.name
  engagementApp.name
]
output admissionsFqdn string = admissionsApp.properties.configuration.ingress.fqdn
output billingFqdn string = billingApp.properties.configuration.ingress.fqdn
output engagementFqdn string = engagementApp.properties.configuration.ingress.fqdn