// P-7.1 — Networking module: VNet, app + data subnets, NSG rules.
//
// Layout (defaults, all parameterized):
//   10.1.0.0/16  ppls-care-vnet
//     ├── 10.1.1.0/24  ppls-care-app   (Container Apps / app tier; NSG attached)
//     └── 10.1.2.0/24  ppls-care-data  (PostgreSQL / data tier)
//
// NSG on the app subnet: allow inbound TCP 5432 from the app subnet only,
// deny all other inbound from the Internet.

@description('Deployment name prefix for all network resources.')
param deploymentName string = 'ppls-care'

@description('Azure region for the network resources.')
param location string = resourceGroup().location

@description('Address prefix for the VNet.')
param vnetAddressPrefix string = '10.1.0.0/16'

@description('Address prefix for the app subnet.')
param appSubnetPrefix string = '10.1.1.0/24'

@description('Address prefix for the data subnet.')
param dataSubnetPrefix string = '10.1.2.0/24'

var vnetName = '${deploymentName}-vnet'
var appSubnetName = '${deploymentName}-app'
var dataSubnetName = '${deploymentName}-data'
var nsgName = '${deploymentName}-nsg'

resource nsg 'Microsoft.Network/networkSecurityGroups@2024-01-01' = {
  name: nsgName
  location: location
  properties: {
    securityRules: [
      {
        name: 'allow-app-to-db-5432'
        properties: {
          priority: 100
          protocol: 'Tcp'
          direction: 'Inbound'
          access: 'Allow'
          sourcePortRange: '*'
          destinationPortRange: '5432'
          sourceAddressPrefix: appSubnetPrefix
          destinationAddressPrefix: 'VirtualNetwork'
        }
      }
      {
        name: 'deny-inbound-from-internet'
        properties: {
          priority: 4096
          protocol: '*'
          direction: 'Inbound'
          access: 'Deny'
          sourcePortRange: '*'
          destinationPortRange: '*'
          sourceAddressPrefix: 'Internet'
          destinationAddressPrefix: 'VirtualNetwork'
        }
      }
    ]
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-01-01' = {
  name: vnetName
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: [
        vnetAddressPrefix
      ]
    }
    subnets: [
      {
        name: appSubnetName
        properties: {
          addressPrefix: appSubnetPrefix
          networkSecurityGroup: {
            id: nsg.id
          }
        }
      }
      {
        name: dataSubnetName
        properties: {
          addressPrefix: dataSubnetPrefix
        }
      }
    ]
  }
}

output vnetId string = vnet.id
output vnetName string = vnetName
// Subnets are declared inline on the VNet above, so their IDs are deterministic.
// Use resourceId() (a pure string build, no API call) instead of reference() to
// the nested Microsoft.Network/virtualNetworks/subnets type, which is not a
// standalone registered provider and fails with NoRegisteredProviderFound.
output appSubnetId string = resourceId('Microsoft.Network/virtualNetworks/subnets', vnetName, appSubnetName)
output dataSubnetId string = resourceId('Microsoft.Network/virtualNetworks/subnets', vnetName, dataSubnetName)
output nsgId string = nsg.id
