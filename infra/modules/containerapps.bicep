// P-7.3 — Container Apps environment + three service apps.
//
// Aligned with the live `ppls-*` container apps already running in ppls-care-rg
// so the CD pipeline UPDATES them instead of creating a parallel `ppls-care-*`
// set:
//   - Environment `<deploymentName>-cae` (= ppls-care-cae, unchanged).
//   - Apps `<appNamePrefix>-<svc>` (= ppls-admissions / ppls-billing /
//     ppls-engagement), external ingress on port 8000, ACR registry pull via
//     passwordSecretRef, 0.25 cpu / 0.5Gi, scale-to-zero.
//
// Secrets are supplied inline by the CD pipeline (GitHub Actions secrets ->
// cd.yml -> az deployment parameters) to match the live apps' inline env. The
// CD pipeline must provide: admissionsDatabaseUrl, billingDatabaseUrl,
// engagementDatabaseUrl, eventGridTopicKey, blobConnectionString, acrPassword.
//
// Images: `<acrServer>/<appNamePrefix>-<svc>:<imageTag>`.
//
// Build: az bicep build --file infra/modules/containerapps.bicep

@description('Deployment name prefix (environment becomes <prefix>-cae).')
param deploymentName string = 'ppls-care'

@description('Container app name prefix (apps become <prefix>-<svc>).')
param appNamePrefix string = 'ppls'

@description('Azure region for the environment and apps.')
param location string = resourceGroup().location

@description('Container registry host (e.g. <acr>.azurecr.io). Empty = unqualified image names.')
param acrServer string = ''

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

@description('ACR password for registry pull (secret).')
@secure()
param acrPassword string = ''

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

var admissionsImage = acrServer == '' ? '${appNamePrefix}-admissions:${imageTag}' : '${acrServer}/${appNamePrefix}-admissions:${imageTag}'
var billingImage = acrServer == '' ? '${appNamePrefix}-billing:${imageTag}' : '${acrServer}/${appNamePrefix}-billing:${imageTag}'
var engagementImage = acrServer == '' ? '${appNamePrefix}-engagement:${imageTag}' : '${acrServer}/${appNamePrefix}-engagement:${imageTag}'

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: environmentName
  location: location
  properties: {}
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
      registries: acrServer == '' ? [] : [
        {
          server: acrServer
          username: split(acrServer, '.')[0]
          passwordSecretRef: '${appNamePrefix}-admissions-acr'
        }
      ]
      secrets: acrServer == '' ? [] : [
        {
          name: '${appNamePrefix}-admissions-acr'
          value: acrPassword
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
      registries: acrServer == '' ? [] : [
        {
          server: acrServer
          username: split(acrServer, '.')[0]
          passwordSecretRef: '${appNamePrefix}-billing-acr'
        }
      ]
      secrets: acrServer == '' ? [] : [
        {
          name: '${appNamePrefix}-billing-acr'
          value: acrPassword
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
      registries: acrServer == '' ? [] : [
        {
          server: acrServer
          username: split(acrServer, '.')[0]
          passwordSecretRef: '${appNamePrefix}-engagement-acr'
        }
      ]
      secrets: acrServer == '' ? [] : [
        {
          name: '${appNamePrefix}-engagement-acr'
          value: acrPassword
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