# studio-checks

The one list of Studio Apps addresses, and the checks that keep everything else in step with it.

- **`addresses.json`**: every app's repository, image and install address, the catalog and the
  shared Caddy script's address, and the addresses that are retired.
  An app with no `install` address (Demo) is installed only from StudioHub's catalog, so only its
  repository, image and catalog entry are checked.
- **`check.py`**: checks a repository's files, or what's published, against that list.
  Standard-library Python, nothing to install.

## Changing an address

1. Change it in `addresses.json`. If it replaces an old one, add the old one to `retired`.
2. Push. The **Addresses** workflow then fails, listing every file and published address that
   still has the old value. Fix those, in each repository and on the website, until it's green.
3. For the website, `python3 check.py htaccess` prints the redirects to paste at the top of
   getstudioapps.com's `.htaccess`, replacing everything from `# BEGIN StudioApps` to
   `# END StudioApps` (it goes above `# BEGIN WordPress`). On OpenLiteSpeed, restart it afterwards. Each run of
   the workflow also shows them in its summary.

StudioHub's install address serves `install/bootstrap.sh` straight from its repository, at the
`ref` in `addresses.json`: `main` until StudioHub's first release, then that release's tag, so the
address only changes when you release.

## What's checked

**Each repository**, in its own CI on every push (and so before every release), and here every
morning:

- no retired address anywhere, except in `CHANGELOG.md` and the places `allow` names;
- every install command uses one of the install addresses, and the app's installer uses its own;
- every `ghcr.io/studioappsorg/…` image and `github.com/studioappsorg/…` repository is one of ours
  (an app's `old_images` count too: the names it was published as before a rename);
- the installer's `DEFAULT_IMAGE`, the README's install command and the release workflow's
  `IMAGE` are the app's.

**What's published**, here every morning:

- each install address redirects to the newest release's `install.sh` (StudioHub's to its
  `bootstrap.sh`), its `/install.sh.sha256` to the release's checksum, and old addresses to the
  new ones;
- each released installer installs the right image, has Unix line endings, matches its checksum,
  and gives its own install address;
- the images the installers use, and every image in the catalog, can be pulled by anyone;
- the catalog only lists our apps, each pinned to `ghcr.io/studioappsorg/<image>@sha256:…`;
- StudioHub's `bootstrap.sh` pins a released image that anyone can pull, and the newest release's
  (the one tagged `latest`), so a release whose digest was never pinned fails the check;
- every installer's shared Caddy script downloads and matches the SHA-256 it pins.

## Running it yourself

```sh
python3 check.py repo ../ledger ledger   # mail, ledger, astro, pages, bookings, forms, contact, members, groups, shop, hub, edge
python3 check.py live
python3 check.py htaccess
```

Each app's CI downloads `check.py` from this repository's `main`, so a change here applies to
every repository at once.
