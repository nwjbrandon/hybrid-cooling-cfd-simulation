# AWS ParallelCluster 3 configuration for one whole-terminal run (part 08, level C).
# run-terminal.sh fills in the ${...} values and deletes the cluster after the run.
Region: ${REGION}
Image:
  Os: ubuntu2204
HeadNode:
  InstanceType: c7g.xlarge
  Networking:
    SubnetId: ${SUBNET_ID}
  LocalStorage:
    RootVolume:
      Size: 100
  Iam:
    AdditionalIamPolicies:
      - Policy: ${NODE_POLICY_ARN}
      - Policy: arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
  CustomActions:
    OnNodeConfigured:
      Script: ${NODE_SETUP_URI}
Scheduling:
  Scheduler: slurm
  SlurmQueues:
    - Name: solve
      CapacityType: ONDEMAND
      Networking:
        SubnetIds:
          - ${SUBNET_ID}
        PlacementGroup:
          Enabled: true
      ComputeResources:
        - Name: hpc7g
          InstanceType: hpc7g.16xlarge
          MinCount: 0
          MaxCount: ${NODES}
          Efa:
            Enabled: true
      Iam:
        AdditionalIamPolicies:
          - Policy: ${NODE_POLICY_ARN}
      CustomActions:
        OnNodeConfigured:
          Script: ${NODE_SETUP_URI}
SharedStorage:
  - MountDir: /shared
    Name: runs
    StorageType: Ebs
    EbsSettings:
      VolumeType: gp3
      Size: ${SHARED_GB}
