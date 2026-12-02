# Ghost on AWS: one-click deploy, no public SSH

Terraform deploys a Ghost blog to one EC2 instance in `eu-central-1`. Readers reach
it over HTTP. There is no SSH: admin access goes only through AWS Systems Manager
(SSM) Session Manager tunnels.

```
reader ──HTTP :80──► Elastic IP ─► EC2 (Amazon Linux 2023, t3.small)
                                     ├─ nginx :80              public blog; /ghost/* → 404
                                     ├─ nginx 127.0.0.1:8080   admin, loopback only
                                     ├─ ghost :2368            internal Docker network only
                                     └─ mysql 8.4              internal Docker network only
admin ──SSM port-forward 8080──► http://localhost:8080/ghost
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

# Ghost admin: forward localhost:8080, then open http://localhost:8080/ghost
aws ssm start-session --region eu-central-1 --target <instance-id> \
  --document-name AWS-StartPortForwardingSession \
  --parameters portNumber=8080,localPortNumber=8080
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
- The Ghost admin panel and Admin API are blocked publicly by nginx. The admin is
  served by a second nginx server published only on the instance's loopback
  (`127.0.0.1:8080`), which the tunnel reaches. This means only someone with IAM
  access can reach the admin, and nobody on the internet can claim the owner
  account on a fresh install.
- Ghost accepts admin logins only from its own public URL. The loopback server
  therefore presents tunnel requests as coming from that URL. This rewrite exists
  only in the loopback server, never in the public one, and it applies only to
  requests from `localhost:8080`.
- The DB passwords are generated on the instance at boot. They are never in git,
  Terraform state, user data or logs.

## Tested (2026-12-01, eu-central-1)

- `./deploy.sh` created the stack and returned once the blog responded (200).
- Public: `/` returns 200. `/ghost`, `/ghost/` and `/ghost/api/admin/*` return 404.
  The Content API returns 200 with the site key, so theme search works.
- Ports 22, 2368 and 8080 are closed from the internet.
- On the instance (SSM): the EIP was attached before any download and the
  compose sha256 check passed. The db, ghost and nginx containers are running.
  Ghost has no host port, and nginx is published on `:80` and `127.0.0.1:8080` only.
- Admin through the SSM tunnel (`localhost:8080/ghost`): created the owner,
  logged in, and published a post. The post appears on the public site and in
  the Content API.
- Not tested end-to-end: that a login from a foreign Origin is rejected; this relies on the nginx map in the admin server.

## Known limits

| Limit | Production would use |
|---|---|
| HTTP only: no domain, so no TLS | A domain with TLS from ACM on an ALB or CloudFront, or Caddy with Let's Encrypt |
| Single instance | An Auto Scaling group behind an ALB, Amazon RDS, and content storage on S3 or EFS |
| No backups | AWS Backup or EBS snapshots through Data Lifecycle Manager, or RDS automated backups |
| Local Terraform state | An S3 backend with state locking and encryption |
