/**
 * Smart Contract Deployment & Transaction Interface (JavaScript)
 * Topic: Enterprise Data Lake Governance Through Schema Integrity and Secure Metadata Administration
 * © SAK Informatics | 2027
 */

const fs = require('fs');
const path = require('path');

const AUDIT_ABI = [
    {
        "inputs": [],
        "stateMutability": "nonpayable",
        "type": "constructor"
    },
    {
        "anonymous": false,
        "inputs": [
            {"indexed": true, "internalType": "bytes32", "name": "payloadDigest", "type": "bytes32"},
            {"indexed": true, "internalType": "address", "name": "actor", "type": "address"},
            {"indexed": false, "internalType": "string", "name": "role", "type": "string"},
            {"indexed": false, "internalType": "string", "name": "operation", "type": "string"},
            {"indexed": false, "internalType": "string", "name": "ipfsCid", "type": "string"}
        ],
        "name": "GovernanceProof",
        "type": "event"
    },
    {
        "inputs": [
            {"internalType": "bytes32", "name": "payloadDigest", "type": "bytes32"},
            {"internalType": "string", "name": "role", "type": "string"},
            {"internalType": "string", "name": "operation", "type": "string"},
            {"internalType": "string", "name": "ipfsCid", "type": "string"}
        ],
        "name": "recordProof",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function"
    },
    {
        "inputs": [{"internalType": "bytes32", "name": "digest", "type": "bytes32"}],
        "name": "isDigestVerified",
        "outputs": [{"internalType": "bool", "name": "", "type": "bool"}],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [],
        "name": "totalProofs",
        "outputs": [{"internalType": "uint256", "name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function"
    }
];

const CONTRACT_ADDRESS = process.env.GOVERNANCE_CONTRACT_ADDRESS || "0x71C6949019bEf86dD8b0C7002AcE22596A9c8F20";

/**
 * Record a schema audit proof to the smart contract
 * @param {object} web3Instance - Web3 or Ethers provider instance
 * @param {string} payloadDigestHex - SHA-256 / Keccak-256 digest in hex (0x...)
 * @param {string} role - Actor role (public, district_officer, state_officer)
 * @param {string} operation - Governance operation slug
 * @param {string} ipfsCid - Pinata IPFS Content Identifier
 * @param {string} senderAddress - Ethereum wallet address
 */
async function recordGovernanceProof(web3Instance, payloadDigestHex, role, operation, ipfsCid, senderAddress) {
    const contract = new web3Instance.eth.Contract(AUDIT_ABI, CONTRACT_ADDRESS);
    const digestBytes32 = payloadDigestHex.startsWith('0x') ? payloadDigestHex : '0x' + payloadDigestHex;
    
    const tx = await contract.methods.recordProof(digestBytes32, role, operation, ipfsCid).send({
        from: senderAddress,
        gas: 220000
    });
    
    return {
        transactionHash: tx.transactionHash,
        blockNumber: tx.blockNumber,
        contractAddress: CONTRACT_ADDRESS,
        events: tx.events
    };
}

module.exports = {
    AUDIT_ABI,
    CONTRACT_ADDRESS,
    recordGovernanceProof
};
