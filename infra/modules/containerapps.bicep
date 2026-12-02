// P-7.3 — Container Apps environment + three service apps.
//
// Creates:
//   - Container Apps environment `<prefix>-cae`
//   - Three Container Apps, one per backend service (each maps to the Docker
//     image built from services/<svc>/Dockerfile, build context = repo root):
//       <prefix>-admissions  -> services/admissions-svc/Dockerfile
//       <prefix>-billing     -> services/billing-svc/Dockerfile
//       <prefix>-engagement  -> services/engagement-svc/Dockerfile
//
// Scale-to-zero: every app has minReplicas = 0 (maxReplicas parameterized).
// Internal endpoints: ingress.internal = true — apps are reachable only from
// within the environment (internal FQDN `<app>.<env>.internal`), never from
// the Internet. The API Management gateway (P-7.6) is the public entry point.
//
// Env from Key Vault: each app declares Key Vault references in its own
// properties.configuration.secrets (secretRef.name = Key Vault secret name);
// the container env resolves them via valueFrom.secretRef. No secret value
// ever passes through Bicep parameters. The environment's system-assigned
// identity needs `get`/`list` on the Key Vault (P-7.5).
//
// Key Vault secret contract (created in P-7.5):
//   <prefix>-admissions-dsn        full async DSN for admissions_svc_role
//   <prefix>-billing-dsn           full async DSN for billing_svc_role
//   <prefix>-engagement-dsn        full async DSN for engagement_svc_role
//   <prefix>-eventgrid-topic-key   Event Grid topic access key (P-7.4)
//   <prefix>-blob-connection-string Blob Storage connection string (P-7.5)
// The DSN secrets embed the server FQDN + role password, so the deploy
// pipeline composes them after the PostgreSQL server (P-7.2) exists.
//
// Non-secret env (inline values, parameterized): EVENTGRID_TOPIC_ENDPOINT,
// BLOB_CONTAINER, NOTIFICATION_PROVIDER, JWT_AUDIENCE, CORS_ORIGINS,
// REDIS_URL (empty = in-process idempotency store; set later when a Redis
// instance is provisioned).
//
// Images: `<acrServer>/ppls-<service>:<imageTag>`. ACR itself is provisioned
// by the CD pipeline (P-8.3); leave acrServer empty to reference unqualified
// image names (e.g. locally built images).
//
// VNet integration: intentionally NOT configured — it requires the
// Microsoft.App/managedEnvironments delegation on the P-7.1 app subnet,
// which is a follow-up hardening step. Until then the apps reach PostgreSQL
// via its public endpoint + firewall rules.
//
// Build: az bicep build --file infra/modules/containerapps.bicep

@description('Deployment name prefix (environment becomes <prefix>-cae).')
param deploymentName string = 'ppls-care'

@description('Azure region for the environment and apps.')
param location string = resourceGroup().location

@description('Container registry host (e.g. <acr>.azurecr.io). Empty = unqualified image names.')
param acrServer string = ''

@description('Image tag for all three service images.')
param imageTag string = 'latest'

@description('Max replicas per app (min is always 0 — scale-to-zero).')
param maxReplicas int = 2

@description('CPU cores per container (whole cores; Bicep has no float param type).')
param cpuCores int = 1

@description('Memory per container (e.g. 1Gi).')
param memory string = '1Gi'

@description('Event Grid topic endpoint URL (set once P-7.4 creates the topic).')
param eventGridTopicEndpoint string = ''

@description('Blob container for document uploads.')
param blobContainer string = 'ppls-docs'

@description('Notification provider for engagement-svc: acs | android_gateway.')
param notificationProvider string = 'acs'

@description('Expected JWT audience claim.')
param jwtAudience string = 'ppls-care'

@description('Comma-separated list of allowed CORS origins.')
param corsOrigins string = '*'

@description('Redis URL for the idempotency store. Empty = in-process store.')
param redisUrl string = ''

var environmentName = '${deploymentName}-cae'

// Key Vault references shared by all three apps (topic key + blob connection
// string). Environment/app secret name == Key Vault secret name (1:1).
var sharedKvSecretRefs = [
  {
    name: '${deploymentName}-eventgrid-topic-key'
    secretRef: { name: '${deploymentName}-eventgrid-topic-key' }
  }
  {
    name: '${deploymentName}-blob-connection-string'
    secretRef: { name: '${deploymentName}-blob-connection-string' }
  }
]

// Per-app Key Vault references: the app's own DSN secret + the shared ones.
var admissionsKvSecretRefs = union(
  [
    {
      name: '${deploymentName}-admissions-dsn'
      secretRef: { name: '${deploymentName}-admissions-dsn' }
    }
  ],
  sharedKvSecretRefs
)

var billingKvSecretRefs = union(
  [
    {
      name: '${deploymentName}-billing-dsn'
      secretRef: { name: '${deploymentName}-billing-dsn' }
    }
  ],
  sharedKvSecretRefs
)

var engagementKvSecretRefs = union(
  [
    {
      name: '${deploymentName}-engagement-dsn'
      secretRef: { name: '${deploymentName}-engagement-dsn' }
    }
  ],
  sharedKvSecretRefs
)

var admissionsImage = acrServer == '' ? 'ppls-admissions:${imageTag}' : '${acrServer}/ppls-admissions:${imageTag}'
var billingImage = acrServer == '' ? 'ppls-billing:${imageTag}' : '${acrServer}/ppls-billing:${imageTag}'
var engagementImage = acrServer == '' ? 'ppls-engagement:${imageTag}' : '${acrServer}/ppls-engagement:${imageTag}'

// Shared (non-secret) env for all three services — mirrors
// shared/ppls_core/config.Settings. DATABASE_URL is added per app below.
var commonEnv = [
  {
    name: 'EVENTGRID_TOPIC_ENDPOINT'
    value: eventGridTopicEndpoint
  }
  {
    name: 'EVENTGRID_TOPIC_KEY'
    valueFrom: { secretRef: '${deploymentName}-eventgrid-topic-key' }
  }
  {
    name: 'BLOB_CONNECTION_STRING'
    valueFrom: { secretRef: '${deploymentName}-blob-connection-string' }
  }
  {
    name: 'BLOB_CONTAINER'
    value: blobContainer
  }
  {
    name: 'NOTIFICATION_PROVIDER'
    value: notificationProvider
  }
  {
    name: 'JWT_AUDIENCE'
    value: jwtAudience
  }
  {
    name: 'CORS_ORIGINS'
    value: corsOrigins
  }
  {
    name: 'REDIS_URL'
    value: redisUrl
  }
]

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: environmentName
  location: location
  properties: {}
}

resource admissionsApp 'Microsoft.App/managedEnvironments/containerApps@2024-03-01' = {
  name: '${deploymentName}-admissions'
  parent: environment
  location: location
  properties: {
    configuration: {
      ingress: {
        internal: true
        targetPort: 8000
      }
      // Key Vault references (see header contract); consumed below via
      // valueFrom.secretRef.
      secrets: admissionsKvSecretRefs
    }
    template: {
      containers: [
        {
          name: 'admissions'
          image: admissionsImage
          env: union(
            [
              {
                name: 'DATABASE_URL'
                valueFrom: { secretRef: '${deploymentName}-admissions-dsn' }
              }
            ],
            commonEnv
          )
          resources: {
            cpu: cpuCores
            memory: memory
          }
        }
      ]
    }
    scale: {
      minReplicas: 0
      maxReplicas: maxReplicas
    }
  }
}

resource billingApp 'Microsoft.App/managedEnvironments/containerApps@2024-03-01' = {
  name: '${deploymentName}-billing'
  parent: environment
  location: location
  properties: {
    configuration: {
      ingress: {
        internal: true
        targetPort: 8000
      }
      secrets: billingKvSecretRefs
    }
    template: {
      containers: [
        {
          name: 'billing'
          image: billingImage
          env: union(
            [
              {
                name: 'DATABASE_URL'
                valueFrom: { secretRef: '${deploymentName}-billing-dsn' }
              }
            ],
            commonEnv
          )
          resources: {
            cpu: cpuCores
            memory: memory
          }
        }
      ]
    }
    scale: {
      minReplicas: 0
      maxReplicas: maxReplicas
    }
  }
}

resource engagementApp 'Microsoft.App/managedEnvironments/containerApps@2024-03-01' = {
  name: '${deploymentName}-engagement'
  parent: environment
  location: location
  properties: {
    configuration: {
      ingress: {
        internal: true
        targetPort: 8000
      }
      secrets: engagementKvSecretRefs
    }
    template: {
      containers: [
        {
          name: 'engagement'
          image: engagementImage
          env: union(
            [
              {
                name: 'DATABASE_URL'
                valueFrom: { secretRef: '${deploymentName}-engagement-dsn' }
              }
            ],
            commonEnv
          )
          resources: {
            cpu: cpuCores
            memory: memory
          }
        }
      ]
    }
    scale: {
      minReplicas: 0
      maxReplicas: maxReplicas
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
output internalEndpointPattern string = '<app>.${environmentName}.internal'