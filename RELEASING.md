# Releasing XZprv

XZprv is a test-only prototype. A release is a tag, a wheel, a source archive
and a checksum file, built by CI from a tree that has already passed its own
gate. Nothing here is production software and the release notes say so.

## What a release is

- a git tag named `v<version>` on `main`;
- `xzprv-<version>-py3-none-any.whl`, the installable artifact;
- `xzprv-<version>.tar.gz`, the source archive;
- four desktop archives, one per platform: `xzprv-linux-x86_64.tar.gz`,
  `xzprv-windows-x64.zip`, `xzprv-macos-arm64.tar.gz` and
  `xzprv-macos-x86_64.tar.gz`, each built and then run on its own runner;
- `SHA256SUMS.txt` over all six payloads, attached to the same release.

Seven files in all.

No signing key is used and none belongs in this repository. The only credential
involved is the token GitHub gives a workflow for its own repository, which
cannot be read from the repository and is not stored anywhere.

## Cutting a release

1. Bump `version` in `pyproject.toml` and commit it to `main`.
2. Wait for CI on that commit to be green: the offline test suite, `make
   security`, and `python3 -m xzprv acceptance`. The release workflow runs the
   same three commands again and refuses to publish if any of them fails.
3. Tag and push the tag:

   ```sh
   git tag v0.1.0
   git push origin v0.1.0
   ```

4. The `release` workflow builds, checksums and publishes. Its run appears under
   the repository's Actions tab; the release appears under Releases. If a
   release for the tag already exists, the workflow uploads the built artifacts
   to it instead of failing on a duplicate; v0.2.0 was published by hand from
   the release form, so its artifacts are the two source archives GitHub
   generates for the tag, checksummed in the release notes.

## Verifying a release

```sh
sha256sum -c SHA256SUMS.txt
python3 -m pip install xzprv-0.1.0-py3-none-any.whl
python3 -m xzprv acceptance
```

The install needs Python 3.11 or newer and nothing else. The acceptance command
exits 0 with the native engine reporting unavailable unless a Monero binary is
configured; that is the expected result on a machine without one, and it is what
CI checks.

## What a release does not mean

- It is a test wallet, not a place to keep money: it holds no funds, it sends on
  stagenet by default, mainnet needs `--accept-mainnet-risk` and sending there is
  untested, and nothing in it is audited.
- It is not audited.
- It carries no support promise and no compatibility promise.

If you are looking for software to hold coins, this is the wrong artifact and
`README.md` says why.

## What the desktop archives do not all carry

Three of the four desktop archives carry the sealed backup; `xzprv-macos-x86_64`
does not. `release.yml` sets `backup: false` for that matrix entry because
`cryptography` publishes no x86_64 macOS wheel for any version the extra allows,
so the pinned install cannot run on an Intel macOS runner. The archive says so in
its own README.txt and the binary refuses `backup` with a message that names the
wheel rather than a pip command its user cannot follow.

The desktop binaries are stamped `0.4.3+<sha>` while the wheel and the sdist say
`0.4.3`. That is deliberate: `release.yml` rewrites `__version__` from the commit
it was built from, so a binary can be traced to the tree it came from, and the
tag is what the wheel is published under.
