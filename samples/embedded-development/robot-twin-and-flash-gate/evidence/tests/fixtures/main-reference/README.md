# Real check results of main on the reference project

The result files of a real run of main's checks (at `a294e7a`), not written by hand. The run used a copy of
`reference-project/` committed as its own git work tree by `alice`, and ran each check in the build container of
`reference-project/tools/Dockerfile` (`rb1-build`, built after that Dockerfile's last change). As the robot app does,
the scenario folder was mounted read-only and the run folder read-write, at the same paths inside:

```bash
docker run --rm --user "$(id -u):$(id -g)" -e HOME=<run> -v <sample>:<sample>:ro -v <run>:<run> \
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' \
    rb1-build <sample>/checks/<check>.sh --results <run>/results [--project <run>/proj]
```

Verdicts: `build`, `static`, `unit` and `size` PASS; `trace` BLOCKED (no `checks/frozen.json` yet); `sbom` BLOCKED (no
bootloader image in the results); `fidelity` and `twin` BLOCKED (the build container is not the twin's environment,
`twin/fidelity/Dockerfile`). These are the real outcomes, which is why the twin checks are BLOCKED placeholders here.

What was changed after the run, and only this:

- the absolute paths of the run folder and the scenario folder are replaced by `/runs/r1/results` and `/sample`;
- in `size.json` and `sbom.json`, the SHA-256 recorded for `build.json` (input `build_result`) is that of the
  `build.json` with the replaced paths;
- of `artifacts/`, only `rb1_fw.spdx.json` is kept, unchanged. The binaries, the link map, the logs and `work/` are
  left out, so the page lists them as recorded but not in the directory.
