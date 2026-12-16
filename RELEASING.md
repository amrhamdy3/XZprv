# Releasing XZprv

XZprv is a test-only prototype. A release is a tag, a wheel, a source archive
and a checksum file, built by CI from a tree that has already passed its own
gate. Nothing here is production software and the release notes say so.

## What a release is

- a git tag named `v<version>` on `main`;
- `xzprv-<version>-py3-none-any.whl`, the installable artifact;
- `xzprv-<version>.tar.gz`, the source archive;
- `SHA256SUMS.txt`, the checksums of both, attached to the same release.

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

The install needs Python 3.10 or newer and nothing else. The acceptance command
exits 0 with the native engines reporting unavailable unless a Monero binary is
configured (and, for the experimental Zcash path that is out of scope, a ZEC
engine); that is the expected result on a machine with neither, and it is what CI
checks.

## What a release does not mean

- It is not a wallet. There is no signing, no broadcasting, no mainnet and no
  real funds anywhere in it.
- It is not audited. The experimental Zcash path is out of scope and proven for
  offline address derivation only, with public test vectors.
- It carries no support promise and no compatibility promise.

If you are looking for software to hold coins, this is the wrong artifact and
`README.md` says why.
