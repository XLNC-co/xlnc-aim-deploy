The pack was built from the published table and the Cal-2027.01 step file in this repository, which were exported from the calibration's own files. Those files are not part of this repository. Their sha256 values are listed in the published table under `upstream_files_sha256`.

The pack is unsigned. It is not a credential.

```
1976bc0de7340809364237cfca239429dc5c68832708db24749c0429df0d990c  ui/severity_table/PUBLISHED_SEVERITY_TABLE.json
ccb42cbe54f50245996997832b29038f148ae30259afaf638a40be63cbb1491d  data/step_values_cal_2027_01.json
```

```
shasum -a 256 ui/severity_table/PUBLISHED_SEVERITY_TABLE.json data/step_values_cal_2027_01.json
```
