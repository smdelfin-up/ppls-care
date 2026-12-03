// P-7.5 — Blob Storage for PPLS-CARE.
//
// Storage account `<prefix>-stg` with two containers:
//   - `docs`     uploaded documents (admissions documents, receipts)
//   - `receipts` payment receipts
//
// SAS is enabled (allowBlobPublicAccess stays false — access is via SAS or
// the account key stored in Key Vault as `<prefix>-blob-connection-string`).
//
// Build:  az bicep build --file infra/modules/storage.bicep

@description('Deployment name prefix for all resources.')
param deploymentName string = 'ppls-care'

@description('Azure region for the resources.')
param location string = resourceGroup().location

// Storage account names must be globally unique, 3-50 chars, lowercase
// alphanumeric + hyphen. Keep the prefix short so the account name stays
// within the 50-char limit for long deployment names.
var storageAccountName = toLower(replace(deploymentName, '-', ''))

resource storageAccount 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: storageAccountName
  location: location
  tags: {
    service: 'ppls-care'
    phase: 'P-7.5'
  }
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: true // SAS enabled (shared access signatures)
    minimumTlsVersion: 'TLS1_2'
    isHnsEnabled: false
    accessTier: 'Hot'
    supportsHttpsTrafficOnly: true
  }
}

// Containers hang off the (implicit) blobServices child of the account.
resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-01-01' = {
  parent: storageAccount
  name: 'default'
}

resource docsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-01-01' = {
  parent: blobService
  name: 'docs'
  properties: {
    publicAccess: 'None'
  }
}

resource receiptsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-01-01' = {
  parent: blobService
  name: 'receipts'
  properties: {
    publicAccess: 'None'
  }
}

output storageAccountName string = storageAccountName
output storageAccountId string = storageAccount.id
output blobEndpoint string = storageAccount.properties.primaryEndpoints.blob
output docsContainerId string = docsContainer.id
output receiptsContainerId string = receiptsContainer.id
