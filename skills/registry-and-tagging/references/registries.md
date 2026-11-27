# Listing and cleaning tags per registry

All commands below are for the user to review and run. Listing is read-only; anything
that deletes is marked **DELETE** and is irreversible.

## Listing tags (input for plan_tags.py)

```bash
crane ls registry.example.com/org/app > tags.txt                 # any OCI registry (go-containerregistry)
skopeo list-tags docker://registry.example.com/org/app > tags.json
gh api --paginate "/orgs/ORG/packages/container/APP/versions" > versions.json     # GHCR (org)
gh api --paginate "/user/packages/container/APP/versions" > versions.json         # GHCR (user)
curl -s "https://hub.docker.com/v2/namespaces/ORG/repositories/APP/tags?page_size=100" > hub.json
aws ecr describe-images --repository-name app --output json > ecr.json   # convert imageDetails to tag objects
```

`plan_tags.py` reads plain lines, skopeo JSON, Docker Hub `results`, GHCR versions
(tags + `created_at` + digest) and lists of `{"tag", "created", "digest"}` objects.

## GHCR

Deleting a package **version** removes the digest and all its tags. To drop only one tag
from a digest that has several, push the other tags elsewhere first; GHCR has no
"untag" call.

```bash
# DELETE: one version (digest) by id
gh api -X DELETE "/orgs/ORG/packages/container/APP/versions/VERSION_ID"
```

The `actions/delete-package-versions` action can delete untagged or old versions in CI;
configure `min-versions-to-keep` and `ignore-versions` (regex for protected tags).

## Docker Hub

Use the Hub UI or the Hub API with a personal access token. **DELETE** via API:
`DELETE /v2/namespaces/ORG/repositories/APP/tags/TAG`.

## Amazon ECR lifecycle policy

```json
{
  "rules": [
    {
      "rulePriority": 1,
      "description": "expire untagged after 7 days",
      "selection": {"tagStatus": "untagged", "countType": "sinceImagePushed", "countUnit": "days", "countNumber": 7},
      "action": {"type": "expire"}
    },
    {
      "rulePriority": 2,
      "description": "keep 20 newest sha- builds",
      "selection": {"tagStatus": "tagged", "tagPrefixList": ["sha-"], "countType": "imageCountMoreThan", "countNumber": 20},
      "action": {"type": "expire"}
    }
  ]
}
```

Preview before applying: `aws ecr start-lifecycle-policy-preview --repository-name app --lifecycle-policy-text file://policy.json`.

## Google Artifact Registry cleanup policies

```json
[
  {"name": "delete-old-untagged", "action": {"type": "Delete"}, "condition": {"tagState": "untagged", "olderThan": "7d"}},
  {"name": "keep-releases", "action": {"type": "Keep"}, "condition": {"tagState": "tagged", "tagPrefixes": ["1.", "2."]}},
  {"name": "keep-recent", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 20}}
]
```

`gcloud artifacts repositories set-cleanup-policies REPO --location=LOC --policy=policy.json --dry-run`
(remove `--dry-run` only after reviewing the result).

## Harbor

Project > Policy > Tag Retention: rules like "retain the most recently pushed 10 artifacts
matching `sha-*`" and "always retain `**` matching `[0-9]*.[0-9]*.[0-9]*`". Run "Dry run"
first. Garbage collection then frees storage.

## Self-hosted registry (distribution)

Deleting manifests requires `REGISTRY_STORAGE_DELETE_ENABLED=true`; storage is only
reclaimed by `registry garbage-collect /etc/docker/registry/config.yml` with the registry
in read-only mode.

## Before any delete

- [ ] Plan reviewed by a person; no deployed digest in the delete list
- [ ] Build cache tags and signatures/attestations (`sha256-*.sig`, `.att`) handled deliberately
- [ ] Dry run / preview run where the registry supports it
- [ ] A rollback version kept for every running major
