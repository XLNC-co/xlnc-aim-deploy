"""Tests of the README text for the seat scorer: the walk-through output, the example orders, the status line, the six
release 1 cells, the tag list, the picker gap counts, the release 1 head of the file, the caller section and the block
"Where to start, and keys". Standard library unittest only; no network, no clock, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import hashlib
import json
import math
import re
import subprocess
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks                            # noqa: E402
from aim.deploy import messages               # noqa: E402
from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402

ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
WALKTHROUGH_COMMAND = ".venv/bin/python3 -B -m aim.deploy.tools.score_order --order data/seat_orders/order_l10.json --format text"
SEAT_HEADING = "## Score with the Cal-2027.01 seats"
CALLER_HEADING = "## Call the seat scorer from another program"
PICKER_HEADING = "## The Cal-2027.01 judge picker"
CELLS_HEADING = "## The six release 1 cells"
KEYS_HEADING = "## Where to start, and keys"
GET_STARTED_HEADING = "## Get started"
# sha256 of README.md from "## Get started" through the end, for the 2.3.0 README. The refreshed top sits above it.
GET_STARTED_ONWARD_SHA256 = "ed433e0dd195918ad9da36e07fc1553f70b6e3f8942d89e7afb2cfb5eb2e99df"
LIMITS_LINK = "[docs/CERTAINTY.md](docs/CERTAINTY.md#limits)"
SCALE_READY = ("AIM Deploy ships with the Model of Hierarchical Complexity (MHC) scale ready to run out of the box.")
RM_15 = "Clone the repository and score with the current default pack from the top of the clone. To score ratings you already hold, no key is needed."
KEYS_BLOCK = (
    KEYS_HEADING,
    "If you hold ratings and want a location and a range, start the main app with `ui/start.sh`. Its seat scorer panel "
    "needs no key. The command under \"Score with the Cal-2027.01 seats\" does the same from a terminal.",
    "To call the scorer from your own program, see \"Call the seat scorer from another program\".",
    "No key is needed to score ratings you hold. Default offline scoring remains $0. Live judge calls are opt-in BYOK "
    "with a key in the environment or pasted in the local wizard. The Judge access screen of the main app keeps no key "
    "value; it shows which judges the keys you have would reach, from the lists you give. A key you paste into the "
    "wizard is held in memory for the session, is never saved to disk, and is sent only when you run a live read.",
    "To check an order before you score it, add `--dry-run` to the command: it names each rating the scorer would "
    "refuse and scores nothing.",
    "A refusal ends with a line that starts with \"What to do:\". A result can start with a line that starts with "
    "\"Warning:\", for a judge that is not pickable from a date in the published table; ratings you already hold from "
    "that judge still score.",
    "To see which judges a set of keys would reach, from lists you give, run `python3 -B -m aim.deploy.tools.judge_access "
    "--help`. That command makes no call and reads no key value.",
)
RM_N9B = ("- The cut values in this repository belong to the Oct 25 pack and its Mode 1 rules. They were not set for seat "
          "results. A seat location is not a level claim. The local app may show a Likely MHC Stage from the Oct 25 linked cuts as a display-only indicator, labeled display only. It is not a level claim. Held claims remain L10 and L11 only; L12 is not covered.")
RM_N21B = ("Rank 1 is not shown to be a better judge than rank 2. The MCpk gap between rank 1 and rank 2 is smaller than "
           "rank 1's own MCpk standard error at 4 of the 5 levels, and smaller than the standard error of the gap at "
           "all 5.")
CHANGED_HEAD_LINES = (3, 7, 15, 41, 47, 48, 49, 50, 53, 58, 61, 63, 68, 73, 75, 98, 101)
# sha256 of each of the first 152 lines of the release 1 README (line text without its newline, UTF-8).
HEAD_SHA256 = (
    "6795207471f42a70739d1bd6dafd3f6d81911f1db97fcd2fd8d2433d4cf4879d",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f47c8907507d601f4c4e9af00df48f3488845341414bd9f7116f3dfcd9a12327",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "17ea6e2d122e478417b82fb249a349edaf39e396a43982912e41a4938f9a59e1",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "8df783a4f58f0b7990814f80dc343cf5d0d4880eb7c98257a39ea354c84eab56",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "5a7790bc137fadd9634b16d9e5691c8d0b816dd9c126cd12e6ee8dad48466768",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "56bb7927aa9ccb16ea51fb16a191fc0fc2078b4043a08302548cf88da19b45b1",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "e897176ef0a869de1fd78ffefa637b409ce4ea0c8c948fd5f5ae130d971fb54d",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "982dfdb3ae5cefea85c683e921d53b33fb9ffeb97cf08383c2e3c5ae281c7e9f",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "09d3aad53a5861139b9a7d9bf330ed4554f9ebdf021b06ff7979089c681f84e7",
    "94f0474bf89252a2cf6f5def84a952eb232d020074cc47219d8aa45f82dfad0d",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "3dae00a26267394a39af438a9ae5b251c1c52dbce61eec45a8f401186929f821",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "e7c35c51dc38cd687f1d65d2cbfe1bc07079977f48854cf763a1fc08e5efbc46",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "14dd537fd90aeea2fb8b279c4607192c7bd595fcbaa9e63d3340cde7bf16d58d",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "5f98ce29e53ef811cc8f34dcb7990e0e913a8282a92402a765da7b165fc14c03",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e656dc61a7f33e31b4f6780ad60130968525abf275b2b5b6a7e676504cc13de7",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "b4bdc62f88deb89d77a3d8a4f30d2a22d2ff8b66afe92dcccbed75422841e0bd",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "5abbb6e0afa730d5045b1f92f91ca1a59c6730552e0ed37d0dd1229fe03066c5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "761297089a9012e61d8e9124e4f3a873cf89409885afe5ed6bd66afbab5b3ae3",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "017282438c131f41be7c2f7e9defb8e1b501c270d4eee7daedcc9dffc1ed76a1",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "272423cae7b2d9ca0672dc2057c0bc8f1a799157329c36a2c126a9b3ce049150",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "c7b1d4784e8be81bdd4553bcb973b14933a05108bc5adc0ca2b29dcbe3602286",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "cffa9f253831d0baa75afdc0be76edef45df6051a3d0bc1fd22d58f06e29d4e0",
    "ad9a34290aa6cbf9c6d7b81f77d69fde863d5060d0c1110451a7390fe96dc01a",
    "ac9e5e01e97b7c4b30cd348fe91e8d7492c619c8be72e1cf292102eba53081e9",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "5f90380cd552eb07848484ff0e6b486c46cabfb9fe8dae730a4b3e921b406be9",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "d377a38c4846159045aeac89b7428451ae78c5b1b59892c0ba0154046d2dcaf3",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "7e26f1e3e0aeabb444dd2b56ec97061738172259aa64d106808a470e03780098",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "4dfef718a7601a3e598a78610e7b22299daf05646c2b98e97103979671078c02",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "8e047b71882ce41d5aa3423e3a16f8b108c76ae6fbab339a51ecd0dc9585d49c",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "d72eb8b763b0e1479f6851870d3828fff7f87e1589f7db89d1bad0e3f4474755",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "a7ffc18f83dd75acd9b9368e88f4d30b0959a8f5849bb04730399c7aaefced26",
    "91a2335e8f8d278a529fa016d1678bcdc2df3df1f174d61e1ad8742ea402d393",
    "82a57480084b856d47c069468b66c34a619dcece3d07dfd1b1c314c5eff6929b",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "89e2042fb8caf15d8823ffda45d8088e6a4f33b92f684f815a9e3e9e5aa87a89",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "5be51e0c59fcd8475cf30140d8af4afd1b2ce1df760d6ac336798dd9854fe527",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "015a86871d7a2b96dea9519451e356a9193e1e06d5e441aef48c0c9b07558672",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "55500f8b55395893dccdd5c4f3297e6f4df763f58306253d18a1c2dec69d5930",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "b839d1b2b703576919548db08bd100e7c9be17820b76bd5bbe386a36507ec127",
    "ff3e4d4dcf7250cae8d622d77c9a6d69aefcf4ab04ef9920218fafe93c0f1991",
    "2190a1a46162beff88348c4ba17fb82e8c2f7b837cfedd478aa78f6a4730314b",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "98d44f057ac3862c6f7575bd6e99b3aee3923d5eae0f064a2e560d2c1d897cd2",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "c7e8ec940df78471678211650679baedf4f2f563118e05cb18d0e29fea334fb9",
    "3c7bdd4989cd07dee8d27cbf467afbd36c473e784abedbe94f315321b8675801",
    "77f16df130d9405cdbd04d7ee661886ccea94d22eec6c319e5e4abd5e7da2fee",
    "d170f51af91a4471128d24133300821c41d79885c5e4851538191cd4a8fd8139",
    "b1f955c715e6dc0e89da64c8ed825c53163ca6edb4d39e6dd07769ef3c198116",
    "9d02a11f5fafae47f0412a626583e85cefd1535002f40939a1a39c0ff9f9122f",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "4d0ee6b3fb68129f900f146146664379440d17dd2b4cc638222138c89fe8029a",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "77301013038dea4c8395aa28286a537ae3b91258c1cb3c1cc0bc33e1f635ed7d",
    "cfc9e28b6d67b5cae403e4e2a0d8e3b94e0a2c2579abb4037da4dada20c3351f",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "63747baa89363ba4ccaeb1a2d790bbc989eab4efd19c5eda40c3b5d41f44ea49",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "00a3cd1aafbf1fd172f6ac45863599b10e8c2d130b536c8fe1c9c002441729c7",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "173498b4f1279a2dab738db840dafc80de21b6813385a24f8754db0364f40637",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "cf7c76054c1aa485739c285677ce01b1c040511c7cd15da04b81545a132f0f5a",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "c4f0a33a4277ab9d0b3bbb85c3dec1c9df5263f7e22a3cace13f2207e700d429",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "987238c3be245ddcec923772958d2251dc8d19b20a7a2ad58c36e7cd239d17ae",
    "7f568fc09139a1515bf0e6f0833b596b1face5763c630c68b2c8bfb1e5689e3e",
    "937daeb992e22fe4a7f082a8a951aa5299091787a958b291a72fe0c66d3eb46c",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "b703c178d488735bf98728764a721307eb4bf5bdefc572430df71d5924690357",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "bc7eea0e2ed91888c043896d9e196aa14599adf9cd1137f43ed608adf0627508",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "cf04c332a9f65f45a15b165e302dc32ee4da71917e52374948561a28ca5c6cc7",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "ede67ba85667ac893c8550ed80840e71245d55aabd563cdf4a61901a544cd061",
    "6e828494049d2a6c41ed905ccfa8465ba6ece045daf03bf9215b35726997a656",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "5f4225e0cdc0c86b8a8793795e706be29d3e298f4c9ac8e7dddbffff38b8734b",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "327e300efb273b3e933664a28313c5798193eb74f9be042fd707707639442e9e",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "558cb97ce13dadc3bdecaaee1736a31ed641ec409df686d5790b8a4cd7633f60",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "bef9519b6212458851717ff61ae8513e6a3a0843f80db1b9fcc4094a8c4db71d",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "4e0f93eb0661b7e0d8fde90a1617dc2e9c39d2478cdd9972d004c4765fc627fe",
    "0db1564be160ab79e3c4cd3ec5d46756605e57afca74b5090e27bc17f49c6d59",
    "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "d8c5e0e75862acae33abcd6ff8f40631a4004d7c090815b9dc651fe89448686a",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "6c5a3eff5665b42c4465ba4e80d9997fa30144e147974d0e1a161728fe8b981b",
    "117b51658a65a2601f9bbaee6e853cd95b3dd8449ec3bb6ba040f1c32491b9a0",
    "83f15b165e0dbfd1d887f4d6e5eb3544f3a0dccfa7913a621d754f725b9bf059",
    "d5b5514fb0928753923e28b940a446c367c5462faa6452ec0a52fc5826e13128",
    "75cc2fede6a8a823602d3fc58694d99c8d181f584bcf735fc240803d51b97903",
    "c1e48836c0a924155b26201c64d88c9b619289740f476d2e0768c7f6dc0d8d3f",
    "537ca0da3f872a8324de8ddd920577aa78c2e30ff8a23c5e3fb3492c03a67532",
    "3b75339c4f4c64fc11854b10150a0bbd4e2c66b427d82b08d56500c8d74445ea",
    "e30a1d14458e71f1b3cd9a2416a2322ece6d417e916319ba2975d492fb5a3467",
    "eed632b9141ef9e65442e1058a9a7362426abf9fa3c19a6497d6d905e03fde2b",
)
# sha256 of the 13 text lines of the caller section, in order (each line without its newline, UTF-8).
CALLER_SHA256 = (
    "46515299b2f418193f169e452d3fea232cd71b22869d08e92f495987b4b9c447",
    "d30f3490453e4cbb1a9cfab4510fbf572bb1fe59fd68d72c1de931610580fe48",
    "b65d9415b17a637931d4776ea1b7f10dd77771ed2e61eb6652340d9d474afacf",
    "509c1d3402213c0ddb75b3aebfbbdfcae46db5a54e9524888b9d6380712f4d91",
    "617a72bec4ffc4ee6b3226321aaf573a0e81e6d10378eff5950795eea86d80c3",
    "ef086b4b89b9bf3ba3452d69e8343067f49bfeff347565009d095245f8cd819f",
    "d30dbb73fb6769716347e67235af95c534b0434ca6c1a20093b5ab87e8579ae1",
    "8d422aa05e67a9547d6c0fe1047ceed7f93c88d6fa1a78784ff6767eb9df64fc",
    "466d0ea590174bab2b018f5821fbdc33ad67b71e93318c1a262a38439ae7ecac",
    "be4f6b1a0037b33efb21d377581019957b66aa8e6baa2d56adb2bcac243b430c",
    "4c22f515a9d9ad5167852ff55ba32c293bbbc2b0c62238c6003377d0aec66266",
    "28ddd77328b8566f89684a76db863ea695140680499f210a1324d1fda46e4a45",
    "ca7bbceccfcf770caaf27f27d80e4d4a162c1f08de6bc57f8e833a86e9ebbb9e",
)
# sha256 of each line that is not empty, in order, of the sections the seat scorer added to the README (each section
# from its heading to the line before the next "## " heading), and of the release 1 lines it rewrote. The tests that
# hold a section's numbers to the data also hold its words to these digests, so a changed word fails a test.
SECTION_SHA256 = {
    "seat": (
        "1b77604d0aecdf3dbfec5a31649f96f0431935dc88978ab43239be4402e0c3ca",
        "4da841e24642ce3d819c256b425488edb591b651bfd8fbd254921ce4f75a39fb",
        "29a7802f26a66a41116bfc3f44759f64e7d7300b4160158da3b98064bbd99f5f",
        "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
        "5213165732e298f7972e7d8645add2b00b4ee4c805101ad3c46f1f22839cb1c6",
        "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
        "bad4e08db9231875bc1c17177507f263506585770586c2a7c44152af35cd34ba",
        "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
        "0ed234fa2652b2e0188dd36659c6428b15f5cf6849a4c045f5e7f691ff0acdb0",
        "c87969dbb268026d608da6f3539b07677cfc5b286a7757b29efc85b22be1165f",
        "aa5be2b7227eb6f0597f8c30bacc1a44914efca34bf8dffb9246efdbcafdeaaa",
        "73080d850636836fee07b4dd9f4806196a10acbcbe8f401ec23c6011ae16f248",
        "94e6ccc6a6220367b9bb874a2ea9efc5823bf69c85c356d51b8e19d372982fe9",
        "c500fe4bdd8fa1189aff4d4690cc0f4951dfac2056790006bc82a0fd9ddf2144",
        "73dbcc84ef142a87f00864390614d0fe0f961af3b115fe54062d2fa8ef3d18e0",
        "fdda0f3ffa0d1f7173a00e891242516fd22b1d8191a47833523497824c9055f2",
        "64f5523abecad622ef4d07224d26b4a3e3cfb86a77036930aa7fffa0b991a376",
        "12d4756826a360a8016b583acaa694d18c9702b0d9246afe5ff57aa51f5f7a5a",
        "93fff2e0bd002d669411cdf72db4ee75f93b431b18ecbe05d7373f2a105055cc",
        "1ed23c8199feee4e3c25efbb2fde575be000f18eff267d8b3d8e47fdb92669c2",
        "7304124b7b65de7952c4470ceca5e992b285145c0db6ce5be84d8b3de7542684",
        "e3ef1fb4181d35ef4097cf9e8905c5f6ccd955ba048325cf26c38816806bbb50",
        "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
        "c34ef4fb79d09aa6d8ff59011f546eb8028e427c7a0c65e4d6d8e250db70260f",
        "8d6aca167b53b3bf303b5efe2cfd5200ac179ef9ba99dfe5287ca2596bd8afca",
        "a205654516c6205274dd3a00d16284ad0215596bff8cbee9b09ea403bc50604f",
        "9cc2f08dd30b9744731aa20af31e999fc479cdcaeb108919f289b79a88566230",
        "c4b51404c6646e42bc39c2a6bcd719bbfd7beb148bf2ae1dddcec8d8a9c15e0c",
        "d63406916d763f75f2ec76d1ebc4a0a66a7121bbcd82a7e77818ee00b13a98d9",
        "06ed7f2dbb15dcc64cdf5d41d73a10cff38c36df4bf6e829c05900880aaca8aa",
        "627f6c4005a0cbfb8a7b7d6fac43f98342ebb957c781b6ec47428b42af8c1586",
        "45128e8f40106c3c39c0a549d391bced68275da19de54b5490ed0f963a3f8a65",
        "faa6d6819038e7ac7ec84be0e4b65e0821dd5eefb87e7cae57a40ff34234406b",
        "5d551e3327200539f830c92477e669ce2f81316232f1a50022d3897a6958bf78",
        "12d3111b246c897b00fa2ad1fe941e04a1a292cddb6c5e1640a79cf023e05340",
        "14a21a411c5176571a8304c359421b4d2f411605c6a3c746d8093cacec47976e",
        "6518afe373ff19591fc1a0f2e11a79e2334cf2eddb46df3750e459ec227cd20f",
        "fcee3c00dfe1c07e6d7a075f8273e540cfbb119d0e9be38fca6407c2f3b1c756",
        "2d05bcadbe3e5451b4214f525c0be3fe531f33186e2ac62779d2173fd63ec332",
        "5e6d911431e488fc4d18e9373fba8f20a239166d18ddc96a4adfcede46a4c289",
        "923e652de1fa976ee2096d80e55dc85e8999100396c1077864a25b29e4a1fc63",
        "e9e6503401e9769987967576a34ddb56d5ae18335694b7b5ff7202cfa4d68329",
        "327434434edd4a3b2a190187b2e658ad35ec5525fbb99d9f274703c025fef6dc",
        "e0d7e76af4377fa35275e07390e4ab24bfbe5fcac9e7307e9f9f7c995377655b",
        "e9a1ebc15d5ead94277bdd0225cdaaf63218ebba14d19ecdc7e4bd79311c4318",
        "5a8f207259aadd0aea0365e8f3ac531aed7f82d5c2e1e03c4c401b3c511da652",
        "c7a2c6787c3931132b5a4c6a20c62de30e3cc485d4cc45bcd3d28697d81696cd",
        "2721b4b50584815a9ba664a7ac6384e0b85bd1f3dbecef0ddf181656e52aedc5",
        "e9e5e9f0e792dad5587235a244da018cdd198dedec6c86f038b1a71205e57861",
        "56693b81b64378298c183b3f80acd91335dc56541cb6aabb31ff513d041d9a51",
        "12353c2702ec4744752186b814cf0366c2f599d6a6725fb4b22a7578785a813f",
        "6ca4ed5a39f43fcaa35f8b743ae4f60b618543c98bba2fe098893b301db1efb6",
        "23cca02b74f386463efa24796c7a9011b0d2c93f0c38b4d15d5d276205b59b43",
        "db3ea1fa1e8c86f22b51ef4ec08382bfb2767b78f153cf281679142d73baf498",
        "afc30bda0eed4abe4f6392b10f5e79c0db3d5a231d724c1fa9bb3e4bc4caf18b",
        "9fd86650e5bf351acd461af77a830a97f7090a36c533820518ea7c068839e415",
        "55553845ce7d4f1283966d88addfcb7af23f5e5bd8dff18e73c9482eb3981fc2",
        "52359656ef84b3cd8b9e9c38d5ea83fe1e350a447f3df98766effa6838d9248b",
        "300be2f43e08fdced8d0a5eb86b296cf451d789f06694f23328c83c045848ec2",
        "948d4812393f9cc5620eb4c5a5e183c73fb91c2ab6c96dd3ef4a700705bd1623",
        "fc788acbc55215bb1436040e626ca136da6bb264551e5e809c1bcd0d772d998d",
        "6e009e6cd20d983bca5ee41e8a5da12f0d563eccdd8ab008e0b73e9c5d13a8e4",
        "efb9947a1b845eb732ed968349adba0eeccc1d01cbf34f50fc68d7f9ee322d9e",
        "c06b9f4244d7d2a91b63200dc4d18bedcf75cfdbf9c0e9089b7f9874436be65b",
        "541307bacda9e79608d02951db3b8b19b6c54b75d13e601be6feafd02e91ae32",
        "1d497c7772eba73e297c42a6cfe5c5667e569ed5e4ee321d50a129af6f0d9612",
        "a537bb17a386874431bc52a2b4f475395373e85fa8c9785d8170b53f58824c9a",
        "6358cb15501b94f8eef4ef7eb40e9aa320209f66dee54b19df7b5111442fdfb9",
        "d44390dc763f729baf3e6c31b2b1c0f8f411317d4f3645d728b96bff2a039c7e",
        "a356802c7646933f03744f0de05c4ccce6d3c954c39faa20c4fd9f736b4b88ff",
        "0255836bdf49326290dde3cd54a52f2eed7bf193df990ab22184b9b1ab453138",
        "f3028c7e2f88ea4731c455cd16670b2b6a3ff276194039b678511889b6ce0716",
        "b5faa576eb30543231a0f8783f79043288b00ce2134a835bdf2e27888715e465",
        "d73c9c56951e3234b5bbd7b53dd82b3e2455fb05c197258579e5019620c62ce0",
        "2ec80c2a971e796aae4c6175b1d881795aa9e60d25dac93eae408b0235a8345b",
        "003b55d68d0679352c73f0784cbf747bdccfb98cf07822ead2afe4f2820b3dca",
        "dd40e5423e87f2b9ca5cec8284ffaabcfd5708129d2f81beb85c3161120076b4",
        "3346e3fa4cb93a6e5c8db7d480e1d020b229ad922770a5e347cc02a236511b50",
        "e836ab7a10fc9b5a64d4b80c1737055395f8074675389cc834aa5b27599bc8e2",
        "ffbcaf6c2d97aff383e2828f679fe80cfcabeaff94b5b2caad5fcca84f5be9fe",
        "edb82cabe834a775ff671d22263b78c84140b888432b076428995e913d1516f8",
        "689619e19969cc826a9600639d474645b141c53043e107522b9c273b6b6457d5",
        "6bff533d15d2cadeb230776b7d69252edf89db7f3d3c0869f3006dec27a4312a",
    ),
    "picker": (
        "a7f76a32017433c59de2121149c9829cc82827ed0b72b57d4f1f6a75143d91b5",
        "e6bba746ae889d03f6a877a3ef1f2e7226a3984bff59f03c63515e375806ce50",
        "81f0b75269afc7babe4e092a3e89a06e484f5eefce64efaf311f4bcef0dd1281",
        "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
        "74fbe2e2400bca79ed2d4fe39c309ea72f4a501a2a3fae7491fc0a0fad3bc25a",
        "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
        "390e163a90aa5c7b19fa94395801d686a891daf552b281680e5920a6871107ff",
        "a37d6ef49917713ac8d17a66e255abda780f57bb8271cb5de67c181b7280d57f",
    ),
    "cells": (
        "4c070cca1239f63e35af827a30d74719ea0dd6bda1c472a7caf379b36e1a9d20",
        "bfddd823f87aca2fa34c51541ea4fbb8e4b78c17e5e351a92852b6b52b702f6f",
        "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
        "acade5ee349ef99a72178f5fea6913082d2d253e2d8f4d4f75188842bdef09e6",
        "6218bd8f29f1bbc06c2126f5497a17cbedbc08510fd0d36a51f11f83c40833e3",
        "c087c1f746646223ea0eac3db9f0cde8338c6238c5b7d0c832071096e119f2cd",
        "6dd5b3f49514131467b7ec421d6b9d81870174234107f023a05b45b165a3dae0",
        "4e415aa4c119c0a563fe8a993a2945d00e303d3caadd66e286ae0cc9c8476d44",
        "f1b901847390b0ed7e374e7c1e464ec17b46a427c487a5ad6cbd2906405083d5",
        "a4c237cd27e9456202d2ac0e7fefcba9b12e1bdc28df6bbcd8e2344ae6383005",
        "0f68a339ca28508ce2bee560082bf3f3a9cd07746c463b8667cef8997742eeee",
        "b87ee92630e4f4964fdb387eb59275966b0b705bdf62480e24e98af1d3c8676a",
    ),
    "release_1": (
        "a19646a7cfae16133f7c72462ae89e406e7569c97cad1e71ab55a17431e59761",
        "11f236955066cba2fa9c687770f93536bec94a073f8299d205a74b07f9cb7465",
    ),
}
REWRITTEN_LINE_SHA256 = {
    3: "3eff5fef019951ef78f1fa08c1d22820caefe8e08505634c52cf099620d7fe8d",
    7: "dad759410db49987a859af11873ad8a39544c35503e2732e7175f598a7a72bb1",
    15: "d318dc50926424f52c61622f2c4b2e00baddff130f69735c38c50d42a524f8be",
    41: "3cdd3d7f318216b0e075eff9e715e26764852d3ded5f1db682f4de4ec22276a8",
    47: "39f84c7ca4bdaff09a8370078e98978fae84e27a3cc908214223e01748ce9ec4",
    48: "b52c735bf49ff8c212e2006c1528cf63922ae93901018e6e7d42e64a72dde68e",
    49: "278541290f948bcc4175015bc200a6aab8a79216aab6e27a40aa7268f2cdb73f",
    50: "55e694053a60f61bd54fdda6995ec12c0199ba0930e44c8693e5d58b9e2a1708",
    53: "fe58734adc3ca0785bfec9144654e85e10e232a0487d35d32157b5f6c01b7772",
    58: "2bbf77d97e88dfa13d10bb8390069606c9d28c178de8844659d497322245cf0e",
    61: "c856627d82b61453dbba033bb91ec70637197db58dc3373ca6d91ee3f31ad19a",
    63: "0d21f9221fdc7560666711d892c1706e4ec7620bf30dfbe7c8f76bc1a9e11fab",
    68: "ec3f540cd05994df9fe031ce01838ce622fb09643887339b9489cfafc5630954",
    73: "eaeec2af9209f1075591c1f7f20d55d97e2f458855418effc27f5c847a37a223",
    75: "3a52fbecba1e7d01db93ecac9fc08cf658b99bee5474357336aa3f826ab3e273",
    98: "0ed234fa2652b2e0188dd36659c6428b15f5cf6849a4c045f5e7f691ff0acdb0",
    101: "76b003b6582f971802968910bf25f4f994cf6cb36314ccc36fcead5a079e9c50",
    156: "73b6341927e8862646db61d2f1bebf0d578a0883f1b4bf855c5d5fc8cdc727d9",
    164: "92aa8896f5b00162faed58587a7107db1acb4f5cdf7aeb8cf211212d255962c0",
}
LICENSE_LINE_SHA256 = "8e25ae538067d64fb983eaf8e4728b2ecf8567a61ad9d6c434a86f6a0cab110e"
RELEASE_1_HEADING = "## Sentences that describe release 1"
CELLS_HEADER = "| judge | level | release 1 row | Cal-2027.01 seat minus the reference location | difference |"
# sha256 of the lower-case names of hosting services and model vendors; the keys block may name none of them.
HOST_NAME_SHA256 = frozenset((
    "0b79cf2de0ee6b8ee227d9ebfe69b91aa92b1d2509641c4b743518447dbc4c68",
    "0caee180da9d0f3f29af4cd0013dc302f229b87ff05b2697f8700f592fb3a955",
    "0cbcb08ff19b748e977474b4837b3f82122abac5e0e77061328cd5aa9eba91aa",
    "22df1c188b2f4e2e12e27a0850250d38c24c8580906c808d20c024673b90330d",
    "2d7f45d7b98b427f824e0c643295583e9cf013faffdb5e7095d070ff85276bf4",
    "3347d0bdd97e6df866abddb2c3de496bbf1ad77d74745b688e70bc73bba31d8c",
    "3ca800b667fe40d7579f7420fa497ccd8106be4581b0c364deacb74ae053ea2c",
    "45d780f82c9247fc1142f8b60c12b6c6cd3d9f23dd836cfa6e84c498d2f83292",
    "59719e65a648bd4677d233821f3e56b1035cc74f11420a21820b4064c2b7ffd9",
    "5d72436256ada53828b51895a94bb8489e9f1ac4fe937a8024ef1594e7045ff6",
    "60965168ce762e949600281ba6d01fee136e5b6e8257b1f216f9025ed324474c",
    "6f7ac1823da81d2e52d1a1549ee69c85bbf8bb56d06682849e7c09da2785ce3b",
    "6fcba5d96a4fadfdd63064cf21da843c31de9a702bbee7fe306d4754fc9dd262",
    "72e8088a05b38ae3cffbc126c1c2095046c7700edab31ce35867ce8ee3ac8932",
    "738e22f0acab814cc0c6a9dfdd1c6a193ea278e48b07f070784d608243e68d8c",
    "77b30b8a88051252a94c391bf8a60d228a53fe85371a95dd7fa13350fbe59ca1",
    "79f43c3b9c23fbdf293bdba80dab38ba194fc1da79187091b3d3760dad840bf8",
    "7d1507284a5757cac6b62708a4ef00bfc5d695256489cb704f12b4b9e6255df2",
    "7d3194f79e645c42e4396dda38be04766810ec6a00d00aced3ffc2a0a1f1a9ef",
    "7ea0a2c0ff0cb88820886758ee1d840e1ca1d56185d0b06ec2342e0f2db17125",
    "7f871cbf905f6e0cd598b11609f33f609e60a61892ac6b37e80cf1de282ee367",
    "86c0ecb1d45c6af6d9f3f0088094c943c22bf2c859eff99ca8d71b4511b0d960",
    "920510199770f4d65cb8aaa2cd12bdb2b8c37f5b3907c50a734a0e3409da2823",
    "add92b9cde2bdbf3daaf65a0db79e9b1a7fa428b71b4d6ce38c742eb6dca0c1c",
    "b23b068c8142639b4246e0e924954869cb48a4de5fa9b73935a4c47231ce84a3",
    "bbdefa2950f49882f295b1285d4fa9dec45fc4144bfb07ee6acc68762d12c2e3",
    "c70eca6b0f88f44d81a41311647e50fda1ac454ec04ffd442b0eb4743a993131",
    "c857d09db23e6822e3600bc06ad8d58f92ed62bc8efd81c753f77048662cb97d",
    "d203a277f19a8f7d78fe8e9a621534b2cbd8ef1f0d809908ffc481e778858872",
    "e1b683e26a3aad218df6aa63afe9cf57fdb5dfaf5eb20cddac14305d67f48a02",
))


def _readme():
    return (TREE / "README.md").read_text(encoding="utf-8")


def _lines():
    return _readme().split("\n")


def _section(heading):
    lines = _lines()
    start = lines.index(heading)
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    return lines[start:end]


def _code_block_after(lines, index):
    start = lines.index("```", index + 1) + 1
    return lines[start:lines.index("```", start)]


def _cli(args, stdin=None):
    out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order"] + args, cwd=str(TREE),
                         input=stdin, capture_output=True, env=ENV)
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _section_digests(heading):
    return [_sha(line) for line in _section(heading) if line]


class ReadmeSeatTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.table = json.loads((TREE / sd.TABLE_FILE).read_text(encoding="utf-8"))

    def test_walkthrough_output_matches_a_real_run(self):
        lines = _lines()
        i = lines.index(WALKTHROUGH_COMMAND, lines.index(SEAT_HEADING))
        self.assertEqual(lines[i - 1], "```")
        self.assertEqual(lines[i + 1:i + 6], ["```", "", "It prints:", "", "```"])
        block = _code_block_after(lines, i + 4)
        self.assertEqual(block, _code_block_after(lines, i + 1))
        self.assertEqual(len(block), 14)
        status, out, err = _cli(WALKTHROUGH_COMMAND.split()[4:])
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(block, out.split("\n")[:-1])
        self.assertEqual(block[1], "Calibration records: Cal-2027.01 band-9 offset only candidate r5. The full release label is in the published table.")
        # The walk-through is the whole section, in the order of its plan; every line of it has its stored digest.
        self.assertEqual(_section_digests(SEAT_HEADING), list(SECTION_SHA256["seat"]))
        self.assertEqual(lines.count("It prints:"), 1)

    def test_each_example_order_scores(self):
        for level in sd.LEVELS:
            name = "order_l%d.json" % level
            self.assertIn("`%s`" % name if level != 10 else "data/seat_orders/" + name, _readme())
            status, out, err = _cli(["--order", "data/seat_orders/" + name])
            self.assertEqual((status, err), (0, ""), level)
            doc = json.loads(out)
            self.assertTrue(doc["scored"])
            self.assertEqual(doc["level_named_by_caller"], level)

    def test_status_line_links_to_limits(self):
        # anchored on the refreshed top, not on a fixed line index
        lines = _lines()
        self.assertEqual(lines.count(GET_STARTED_HEADING), 1)
        top_lines = lines[:lines.index(GET_STARTED_HEADING)]
        top = "\n".join(top_lines)
        limits = [line for line in top_lines if LIMITS_LINK in line]
        self.assertEqual(len(limits), 1)
        line = limits[0]
        self.assertIn(LIMITS_LINK, line)
        self.assertIn("Each result names what its standard error leaves out", line)
        self.assertIn("COMMUNITY / UNSIGNED", line)
        self.assertIn("not a credential", line)
        self.assertIn(SCALE_READY, top)
        self.assertEqual(_readme().count(LIMITS_LINK), 1)

    def test_six_cell_numbers_match_the_data(self):
        section = _section(CELLS_HEADING)
        ref = json.loads((TREE / "data" / "step_values_oct25.json").read_text(encoding="utf-8"))["reference_location"]
        self.assertIn("(%.4f)" % ref, "\n".join(section))
        release_1 = {(r["judge"], r["level"]): r["severity"] for r in self.table["rows"]}
        self.assertEqual(len(self.table["rows"]), 6)
        self.assertEqual(len({r["judge"] for r in self.table["rows"]}), 3)
        self.assertEqual({r["level"] for r in self.table["rows"]}, {10, 11})
        # One row for each release 1 row whose identity string has a seat, in the order of the published table.
        same_string = [(r["judge"], r["level"]) for r in self.table["rows"]
                       if (r["judge"], r["level"]) in self.data.seats]
        self.assertEqual(len(same_string), 4)
        table = _code_block_after(section, 0)
        self.assertEqual(table[0], CELLS_HEADER)
        rows = table[1:]
        self.assertEqual([line for line in section if line.startswith("| ")], [CELLS_HEADER] + rows)
        self.assertEqual(len(rows), len(same_string))
        for (judge, level), line in zip(same_string, rows):
            moved = self.data.seats[(judge, level)].severity - ref
            self.assertEqual(line, "| %s | L%d | %+.3f | %+.3f | %+.3f |" % (
                judge, level, release_1[(judge, level)], moved, moved - release_1[(judge, level)]))
        self.assertEqual(_section_digests(CELLS_HEADING), list(SECTION_SHA256["cells"]))
        text = "\n".join(section)
        m = re.search(r"The seated identity is `([^`]+)`, a different identity string with its own step values \(L10: "
                      r"([+-]\d+\.\d{3}) in release 1, ([+-]\d+\.\d{3}) for the seated identity, a difference of "
                      r"([+-]\d+\.\d{3}); L11: ([+-]\d+\.\d{3}), ([+-]\d+\.\d{3}), ([+-]\d+\.\d{3})\)", text)
        self.assertIsNotNone(m)
        seated = m.group(1)
        bare = sd._base_identity(seated)
        self.assertNotIn((bare, 10), self.data.seats)
        self.assertNotIn((bare, 11), self.data.seats)
        # The sentence on the step values: one judge's steps differ between the two files; the other's have the same
        # shape (equal after each set is centered on its mean), and its seat is one value at every level.
        m2 = re.search(r"The step values of `([^`]+)` also differ between the two files\. For `([^`]+)` the step shape "
                       r"is the same, and its seat is one value for all levels where release 1 had one value per "
                       r"level\.", text)
        self.assertIsNotNone(m2)
        old_steps = json.loads((TREE / "data" / "step_values_oct25.json").read_text(encoding="utf-8"))["judges"]

        def centered(values):
            mean = math.fsum(values) / len(values)
            return [v - mean for v in values]

        for judge, same in ((m2.group(1), False), (m2.group(2), True)):
            seats = [s for (i, _lv), s in self.data.seats.items() if i == judge]
            gap = max(abs(a - b) for a, b in zip(centered(old_steps[judge]["steps_own_raw"]), centered(seats[0].steps)))
            self.assertEqual(gap < 1e-9, same, judge)
        seats = [s for (i, _lv), s in self.data.seats.items() if i == m2.group(2)]
        self.assertEqual(len({s.severity for s in seats}), 1)
        self.assertEqual(len({release_1[k] for k in release_1 if k[0] == m2.group(2)}), 2)
        for level, (r1, seat, diff) in ((10, m.group(2, 3, 4)), (11, m.group(5, 6, 7))):
            moved = self.data.seats[(seated, level)].severity - ref
            self.assertEqual(r1, "%.3f" % release_1[(bare, level)])
            self.assertEqual(seat, "%.3f" % moved)
            self.assertEqual(diff, "%+.3f" % (moved - release_1[(bare, level)]))

    def test_cut_values_sentence_is_in_the_seat_section(self):
        self.assertIn(RM_N9B, _section(SEAT_HEADING))
        self.assertEqual(_lines().count(RM_N9B), 1)

    def test_tag_list_equals_the_table_glosses(self):
        section = _section(SEAT_HEADING)
        start = section.index("### Tags")
        lines = [line for line in section[start:] if line.startswith("- `")]
        glosses = self.table["calibrations"]["tag_glosses"]
        self.assertEqual(len(lines), 12)
        self.assertEqual(len(glosses), 12)
        for line, (tag, gloss) in zip(lines, glosses.items()):
            self.assertTrue(gloss.startswith(tag))
            self.assertEqual(line, "- `" + tag + "`" + gloss[len(tag):])
        self.assertEqual(dict(self.data.tag_glosses), glosses)

    def test_picker_section_states_both_gap_counts(self):
        self.assertIn(RM_N21B, _section(PICKER_HEADING))
        below_own, below_gap = 0, 0
        for level in sd.LEVELS:
            by_rank = {s.rank_within_order: s for (i, lv), s in self.data.seats.items() if lv == level}
            first, second = by_rank[1], by_rank[2]
            gap = first.mcpk - second.mcpk
            self.assertGreaterEqual(gap, 0.0)
            below_own += gap < first.mcpk_se
            below_gap += gap < math.sqrt(first.mcpk_se ** 2 + second.mcpk_se ** 2)
        self.assertEqual((below_own, below_gap), (4, 5))
        self.assertEqual(_section_digests(PICKER_HEADING), list(SECTION_SHA256["picker"]))

    def test_nothing_changed_at_or_above_line_152_except_the_listed_lines(self):
        # anchored on the Get started body and the rewritten line text, not on fixed line indexes
        lines = _lines()
        text = _readme()
        self.assertEqual(lines.count(GET_STARTED_HEADING), 1)
        self.assertEqual(_sha(text[text.index(GET_STARTED_HEADING):]), GET_STARTED_ONWARD_SHA256)
        self.assertEqual(lines.count(RM_15), 1)
        self.assertGreater(lines.index(RM_15), lines.index(GET_STARTED_HEADING))
        # Each release 1 line rewritten for release 2 holds its new text. Line 7 was the old status line; the
        # refreshed top is held by test_status_line_links_to_limits. The other rewritten lines stay word for word.
        self.assertEqual(sorted(REWRITTEN_LINE_SHA256), sorted(CHANGED_HEAD_LINES + (156, 164)))
        present = [_sha(line) for line in lines]
        for number, digest in REWRITTEN_LINE_SHA256.items():
            if number == 7:
                self.assertNotIn(digest, present, number)
                continue
            self.assertIn(digest, present, number)
        license_lines = [line for line in lines if line.startswith("The code, data files and ")]
        self.assertEqual([_sha(line) for line in license_lines], [LICENSE_LINE_SHA256])
        self.assertEqual(_section_digests(RELEASE_1_HEADING), list(SECTION_SHA256["release_1"]))
        self.assertEqual(len(HEAD_SHA256), 152)

    def test_forbidden_readme_strings_absent(self):
        text = _readme()
        new = text[text.index(KEYS_HEADING):text.index("## Run the tests")]
        for bad in ("at 95%", "Monte Carlo", "87" + "%", "98" + "%", "about 1" + "%", "87 to 98", "CANDIDATE wording (",
                    "%", "IN_SIMULATION_STUDY_SCOPE"):
            self.assertNotIn(bad, new, bad)
        self.assertNotIn("confidence", new.lower())
        claim = r"(?<!un)c[e]rtified (level|range)"      # the release 1 pattern, written so this file holds no barred word
        self.assertIsNone(re.search(claim, new, re.I))
        self.assertIsNone(re.search(claim, text, re.I))
        self.assertNotIn("at 95%", text)
        self.assertEqual(seat_checks.barred_word_hits(new), [])

    def test_caller_section_lines_have_the_stored_digests(self):
        section = _section(CALLER_HEADING)
        text_lines = [line for line in section if line and line != "```"]
        self.assertEqual(len(text_lines), 13)
        self.assertEqual([_sha(line) for line in text_lines], list(CALLER_SHA256))
        raw = "\n".join(section)
        self.assertNotIn("%", raw)
        self.assertEqual(seat_checks.barred_word_hits(raw), [])
        for line in text_lines:
            self.assertNotIn("\r", line)
        self.assertEqual(section[-1], "")

    def test_caller_section_command_runs(self):
        section = _section(CALLER_HEADING)
        (command,) = _code_block_after(section, 0)
        argv = command.split()
        self.assertEqual(argv[:5], ["python3", "-B", "-m", "aim.deploy.tools.score_order", "--order"])
        example = (TREE / "data" / "seat_orders" / "order_l11.json").read_bytes()
        status, out, err = _cli(argv[4:], stdin=example)
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(json.loads(out)["scored"])
        replay = json.loads((TREE / "tests" / "seat_replay.json").read_text(encoding="utf-8"))
        not_json = {p["name"]: p["order_text"] for p in replay["pairs"]}["not_json"]
        status, out, err = _cli(argv[4:], stdin=not_json.encode("utf-8"))
        self.assertEqual((status, err), (3, ""))
        self.assertFalse(json.loads(out)["scored"])
        names = set(re.findall(r"`aim\.deploy\.seat_scoring\.([A-Za-z_]+)`", "\n".join(section)))
        self.assertEqual(names, {"ORDER_JSON_SCHEMA", "score_order_document"})
        for name in names:
            self.assertTrue(hasattr(ss, name), name)

    def test_start_and_keys_block_text_and_place(self):
        lines = _lines()
        start = lines.index(KEYS_HEADING)
        block = lines[start:start + 2 * len(KEYS_BLOCK)]
        self.assertEqual(block[0::2], list(KEYS_BLOCK))
        self.assertEqual(block[1::2], [""] * len(KEYS_BLOCK))
        self.assertEqual(lines[start + 2 * len(KEYS_BLOCK)], SEAT_HEADING)
        self.assertEqual(lines[start - 2], "- 64: the arguments were refused. Nothing was read.")
        self.assertEqual(lines[start - 6], "### Exit codes")
        self.assertLess(lines.index("## The judge picker"), start)
        self.assertEqual(lines.count(RM_15), 1)
        self.assertGreater(lines.index(RM_15), lines.index(GET_STARTED_HEADING))
        self.assertIn("no key is needed", RM_15)
        self.assertGreater(lines.index(SEAT_HEADING), lines.index(RM_15))
        self.assertEqual(lines.count(SEAT_HEADING), 1)

    def test_keys_block_names_no_hosting_service(self):
        text = "\n".join(KEYS_BLOCK)
        self.assertIn("\n\n".join(KEYS_BLOCK), _readme())
        for word in re.findall(r"[A-Za-z][A-Za-z0-9.-]*", text):
            for part in [word] + re.split(r"[.-]", word):
                self.assertNotIn(_sha(part.lower()), HOST_NAME_SHA256, word)
        self.assertNotIn("http", text)
        self.assertIsNone(re.search(r"\b[a-z0-9-]+\.(ai|com|io|net)\b", text))
        self.assertEqual(len(HOST_NAME_SHA256), 30)

    def test_dry_run_command_of_the_block_runs(self):
        self.assertIn("add `--dry-run` to the command", KEYS_BLOCK[4])
        argv = WALKTHROUGH_COMMAND.split()[4:]
        status, out, err = _cli(argv[:argv.index("--format")] + ["--dry-run"])
        self.assertEqual((status, err), (0, ""))
        doc = json.loads(out)
        self.assertEqual(doc["schema"], ss.CHECK_SCHEMA)
        self.assertFalse(doc["would_be_refused"])
        status, out, err = _cli(argv + ["--dry-run"])
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out.split("\n")[0], doc["summary"])

    def test_readme_prefix_words_equal_the_message_constants(self):
        rm_k6 = KEYS_BLOCK[5]
        self.assertIn(rm_k6, _lines())
        self.assertEqual(re.findall(r'"([^"]+)"', rm_k6),
                         [messages.REMEDY_PREFIX.rstrip(" "), messages.WARNING_PREFIX.rstrip(" ")])


if __name__ == "__main__":
    unittest.main()
