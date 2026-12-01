# Ghost on AWS: one-click deploy, no public SSH

Terraform deploys a Ghost blog to one EC2 instance in `eu-central-1`. Readers reach
it over HTTP. There is no SSH: admin access goes only through AWS Systems Manager
(SSM) Session Manager tunnels.

```
reader ──HTTP :80──► Elastic IP ─► EC2 (Amazon Linux 2023, t3.small)
                                     ├─ nginx :80      public blog; /ghost/* → 404
                                     ├─ ghost :2368    bound to 127.0.0.1 only
                                     └─ mysql 8.4      internal Docker network only
admin ──SSM port-forward 2368──► http://localhost:2368/ghost
```

## Prerequisites

- Terraform >= 1.10, AWS CLI v2, AWS Session Manager plugin
- AWS credentials that can manage EC2, EIP and IAM (`AWS_PROFILE` is respected)

## Deploy

```bash
./deploy.sh
```

This checks the tools and your AWS identity, then runs `terraform init` and
`apply`. It waits until the blog responds, then prints:

- the blog URL
- the SSM shell command
- the admin tunnel command

First boot takes about 3–5 minutes. Cost is about $0.03/hour: a t3.small, a public
IPv4 address and 20 GB of gp3 storage.

## Connect

Use the commands that `deploy.sh` printed. You can show them again with
`terraform output`.

```bash
# Shell on the instance
aws ssm start-session --region eu-central-1 --target <instance-id>

# Ghost admin: forward localhost:2368, then open http://localhost:2368/ghost
aws ssm start-session --region eu-central-1 --target <instance-id> \
  --document-name AWS-StartPortForwardingSession \
  --parameters portNumber=2368,localPortNumber=2368
```

On your first visit to the admin, create the owner account. The bootstrap log is
in `/var/log/ghost-bootstrap.log`. The app is in `/opt/ghost` (`sudo docker compose ps`).

## Destroy

```bash
./destroy.sh
```

This removes everything `deploy.sh` created, including the blog data.

## Why there is no SSH

- The security group has no port 22 rule, and the instance has no key pair.
  There is nothing to brute-force and no keys to rotate or leak.
- Session Manager connects out from the instance's SSM agent. Access is controlled
  by IAM, and every session start is recorded in CloudTrail.
- The Ghost admin panel and Admin API are blocked publicly by nginx. Ghost listens
  only on the instance's loopback interface. This means only someone with IAM
  access can reach the admin, and nobody on the internet can claim the owner
  account on a fresh install.
- The DB passwords are generated on the instance at boot. They are never in git,
  Terraform state, user data or logs.

## Known limits

| Limit | Production would use |
|---|---|
| HTTP only: no domain, so no TLS | A domain with TLS from ACM on an ALB or CloudFront, or Caddy with Let's Encrypt |
| Single instance | An Auto Scaling group behind an ALB, Amazon RDS, and content storage on S3 or EFS |
| No backups | AWS Backup or EBS snapshots through Data Lifecycle Manager, or RDS automated backups |
| Local Terraform state | An S3 backend with state locking and encryption |
