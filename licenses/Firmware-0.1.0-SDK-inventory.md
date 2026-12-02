# Firmware 0.1.0 SDK archive evidence

Application image SHA-256 `074d61dae2fcd999d6503629c04c17ca277d63a8ffc49b2bd683a8b39dc1d4e1`; original linker map SHA-256 `5757399c6745c57b36480136a00370e3630af438cb4585916422c3591acf4725`. These SDK archives contributed observed nonzero allocated-address input sections in the original link map. Counts are distinct observed archive members, not exhaustive component or file-level licence conclusions; linker-generated and other sections may not be captured. Hashes refer to the recovered matching cached framework package (`3.20017.241212+sha.dcc1105b`), not necessarily upstream source builds. No local paths or build logs are published.

| SDK archive | Observed members | SHA-256 |
| --- | ---: | --- |
| ld/libbtbb.a | 1 | `9ce018fb5d7753318ccf1e8386ced5d45a0b0d90f07352946a03c8689539073f` |
| ld/libbtdm_app.a | 51 | `3a766cbdf78cde3d2d0eee40bf601c09be88c6589a629815e8d59b91b271d1dc` |
| ld/libphy.a | 19 | `c8f6c6821c7e8e28c97f3a797e322d9987a0f3fd5f5da5e971ab0111ba513160` |
| lib/libapp_update.a | 2 | `63b0e765f044b9c4f58e8b4c5643daa902bb243210747e8b1df88c67c4520f9d` |
| lib/libbt.a | 1 | `48fe8a1427a6476e2a8671bc893bd0e346d1658f3714b97d25ca091487748365` |
| lib/libcoexist.a | 4 | `0c61713a461511973e0d4270bcf6c75587fb5da361f0636c8346c960516ef05a` |
| lib/libcore.a | 1 | `193092d7be420934e1a865fccfa50f223e6829cd0f47ebbc6b0d4940c7bfb981` |
| lib/libcxx.a | 1 | `295951e87b7152a7364d45f5435ac24408a80dbe32fedf326e97edda8fc60412` |
| lib/libdriver.a | 17 | `b8ab992d477263dba3306c057af7cb08f2808a22bc6aeec668c3a0d20e189773` |
| lib/libefuse.a | 5 | `c65c8266bfa4170e534f9e3a9c744566f09f1f8e71da6bdf60ce9488be5a1ff2` |
| lib/libesp_adc_cal.a | 2 | `36de51bcb789367a734fc0bec4ffc1fc375efeb94382a6c420bf239654d6128e` |
| lib/libesp_common.a | 1 | `aa3b7a5f964bc7c7bfae623e64b15b695db268dd704b1fa7f967dad519f67b5f` |
| lib/libesp_diagnostics.a | 2 | `69f28fb584e5a44cab0739d53679e78304e45d42ebd76f3e12eb8cf5d973007a` |
| lib/libesp_eth.a | 1 | `ae4966a227553730bd9ab1bf19bfc5179aa1c13ae09374670c2b831215d9b3d1` |
| lib/libesp_event.a | 3 | `32b0bdae4f59c6f09fab85c221cd459b4a44567ca4ad753807f9f7172eac70b2` |
| lib/libesp_ipc.a | 3 | `2bdbbe5e2669143738b2bbd89203eda25476960b5d4f6ce15c512513ae36fcc5` |
| lib/libesp_lcd.a | 3 | `941461c7062cdd9eedcf018563a8b3009867c8241bb55659265b6a58804b96aa` |
| lib/libesp_netif.a | 5 | `0d67fa2f45582ae11364fce8237146c9db9ead20cf5bf19cb15cd47d93a9c4de` |
| lib/libesp_phy.a | 3 | `b63a6ce02ad6490c3351964f2d901c2d468f3865a7d64187a287ae66eba7b3e1` |
| lib/libesp_pm.a | 2 | `60529aeaf1cd94b41983383ceec240d1f43256f86faf8d9357f9e7d6050d9191` |
| lib/libesp_ringbuf.a | 1 | `71dedf0f14aa64031c973b73279a88f9c4ec83ccfef331fe01e3532183cafc8c` |
| lib/libesp_rom.a | 5 | `fd3ad8b4552687a2722288fdf8069e43ab01440196dbf3cd6c77cb994be2fbd6` |
| lib/libesp_timer.a | 4 | `b09bd4231f011c0dc6f09900aa05f6df48f237d34b78965c746f777f5e9fc7bc` |
| lib/libesp_wifi.a | 6 | `cb06edb694b149bed9b9691be7942281549868e5e59624036da4ccaeb7d72175` |
| lib/libespcoredump.a | 5 | `8f8b9e9d1e7853232b113cff78c0e62f8939fc4026abd190512134d985695392` |
| lib/libhal.a | 30 | `ba8f1f141062b0b567029d0bf21ed4981426870f8ae2d33ba1bfd91d32bf5fc7` |
| lib/libheap.a | 7 | `8108f23266178230dc27c03ac62b538a990a2a90d638503e3a1f3c482ea41513` |
| lib/libjson.a | 1 | `04a1df04bb1e0dce3326f511ed68f317081e08caf4f094d6cb4eab172119e2f6` |
| lib/liblog.a | 2 | `6ebbc908c98f6dca8a03533e95877d217b21a8a7777bfe0cded98dc228f4a2fc` |
| lib/liblwip.a | 43 | `8d9f1c6ef5abcf086759e3032938ef8df2c06125c0735242a0a079d277ef593d` |
| lib/libmbedcrypto.a | 24 | `abdaf759ee17aa697468427b55a86c6c0082ac4cdeb643a63d8b3ac2df324633` |
| lib/libnet80211.a | 34 | `6aae206c85e9009a24cd1f28ce535e2a2d578d9687fe2dc77d4697d45ebc8d0f` |
| lib/libnewlib.a | 11 | `dbac7546c93c387a82f3a83cf6985468ad0c26177c391251bde37dac7725511f` |
| lib/libnvs_flash.a | 10 | `f4163a6e3bb66867d06c5e7f33226f1941f123b77f358cc02e30021b1a2bf983` |
| lib/libpp.a | 18 | `369fa64aefd5d147062fd11288f3933b192dc5d9adfbefcafdd94ae9ac9de32e` |
| lib/libprotocomm.a | 1 | `3858c1b234129522a6bbbbdb07537fa0d6b619ef44725d290beedef238b79eb3` |
| lib/libpthread.a | 4 | `c99c47275fdf44c290e154b83b16cc0a62427a82d2875409e0eafe2945088ab1` |
| lib/libsmartconfig.a | 4 | `abd9da8b00c3440452c0386f3cee1a16886d9ece3bbecc7cf7e8eea2b94a355c` |
| lib/libsoc.a | 13 | `a484ab659effaaecbd5fe75d20d4ef293e1a54de5034f10add071d597c7fae45` |
| lib/libtcpip_adapter.a | 1 | `624b198973b01d0df08d758fd1911ab221f006650f40e46c955c8e394fa2c09a` |
| lib/libvfs.a | 4 | `b70865ab418f4f4cc516e234e0011e975164f70b3282df197fd325b061308ed9` |
| lib/libwifi_provisioning.a | 1 | `ee55767957e3bb116f670f1ba0a46f0ceadc4c5292884dcc6f7c5ab63c08f7e9` |
| lib/libwpa_supplicant.a | 36 | `fdef973bbfa85c926c5a8266c34cfe0f4aab83d6a835522b24356afe31f52b31` |
| lib/libxt_hal.a | 4 | `4823e6c657199a6726f3163f15e1222edb85a8a33eeaafd2aad0cc06150cc4ec` |
| lib/libxtensa.a | 2 | `42eda0b774a63e71e4b3b4ea983aa2a45374779eae270786272d93cfc30f1293` |
| qio_opi/libbootloader_support.a | 7 | `569a073995d954de64877037de9f211c9f711d3bbe4755b316f8bcf6aab3fc6d` |
| qio_opi/libesp_hw_support.a | 20 | `a350af1d93e08a84d7b48dffc48e10cd39a884953b60f349951aed0b0a43f3e8` |
| qio_opi/libesp_system.a | 23 | `e618e0fc82ba95afd3d556cd9d76e8e4c2e3159f257947a7810ff7076afd92bb` |
| qio_opi/libfreertos.a | 13 | `258c4cc7c1d878cfb2a0a5a76344e4b4e8db326da95b4471f99430c8557c82f8` |
| qio_opi/libspi_flash.a | 21 | `5a03c3a60664351698feaa706dd690a3894ff01f714443a3cdb2950e4f8cf623` |

## Boot assets

- `boot_app0.bin` (8,192 bytes, SHA-256 `f94c5d786a7a8fab06ac5d10e33bf37711a6697636dc037559ea19cc410a17f0`) matches the upstream [Arduino OTA data image](https://github.com/espressif/arduino-esp32/blob/dcc1105b0cf1322a437b354c336f2abf72b7e512/tools/partitions/boot_app0.bin) by Git blob `13562cabb9648287fdf70d2a22789fdf1e4156b4`. The bytes are OTA-selection metadata (two sectors, 12 non-erased bytes), not a separate executable. The [partition table CSV and generator](https://github.com/reposandreps/LFTVBT/tree/b452ba4110f25089244bf82e3017e900223a7a7b/third-party/arduino-esp32/tools) are archived; the released partition table SHA-256 is `1d9cca96de0fe07ad7fc0648b9878ddecd9ce565e38b589ad20fea698ed4c80c`.
- `bootloader.bin` (15,104 bytes, SHA-256 `1776e4dd896a69d0a5c2e79957b0e2a88aa4129b1381d6478683515a1f6af343`) is executable ESP-IDF bootloader code, with embedded bootloader-support component paths. The framework builder converts a packaged bootloader ELF; [ESP-IDF bootloader source](https://github.com/espressif/esp-idf/tree/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/bootloader) and [bootloader support](https://github.com/espressif/esp-idf/tree/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/bootloader_support) are the identified base revision, not a verified exact corresponding build. The [Arduino library builder](https://github.com/espressif/esp32-arduino-lib-builder/tree/release/v4.4) supplies the upstream SDK construction workflow. The exact builder revision, modifications, bootloader ELF selection and file-level licence inventory remain unresolved.

## Additional retained SDK component

`libesp_diagnostics.a` contributes `esp_diagnostics_log_hook.c.obj` and `esp_diagnostics_utils.c.obj`. Embedded source paths identify ESP RainMaker's ESP Insights diagnostics component. The matching SDK headers identify Copyright 2021 Espressif Systems (Shanghai) PTE LTD and Apache-2.0; see [ESP Insights upstream](https://github.com/espressif/esp-insights) and [Apache-2.0 text](ESP-IDF-4.4.7-Apache-2.0.txt). The exact vendored revision has not been recovered. Other component source-level copyright notices and SDK dirty modifications still need reconciliation.

## Additional file-level licence attribution

The [ESP-IDF copyright and licence inventory at the identified base revision](https://github.com/espressif/esp-idf/blob/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/docs/en/COPYRIGHT.rst) identifies additional non-Apache terms. The original link map shows allocated sections from `heap_tlsf.c.obj`, `ubsan.c.obj`, `fastpbkdf2.c.obj`, Xtensa HAL/interrupt objects and numerous net80211 objects. The notices below are from that base source revision; the dirty SDK build is not fully source-matched. The vendor net80211 archive itself matched the pinned upstream binary; IDF's attribution also identifies FreeBSD net80211 (Copyright 2004–2008 Sam Leffler and Errno Consulting, BSD). The exact vendor fork's file-level copyright and licence inventory is not established by that archive match; see [FreeBSD net80211 upstream](https://github.com/freebsd/freebsd-src/tree/main/sys/net80211) and the IDF copyright inventory above.

### TLSF allocator — BSD-3-Clause

[Source notice](https://github.com/espressif/esp-idf/blob/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/heap/heap_tlsf.c).

```text
/*
** Two Level Segregated Fit memory allocator, version 3.1.
** Written by Matthew Conte
**	http://tlsf.baisoku.org
**
** Based on the original documentation by Miguel Masmano:
**	http://www.gii.upv.es/tlsf/main/docs
**
** This implementation was written to the specification
** of the document, therefore no GPL restrictions apply.
**
** Copyright (c) 2006-2016, Matthew Conte
** All rights reserved.
**
** Redistribution and use in source and binary forms, with or without
** modification, are permitted provided that the following conditions are met:
**     * Redistributions of source code must retain the above copyright
**       notice, this list of conditions and the following disclaimer.
**     * Redistributions in binary form must reproduce the above copyright
**       notice, this list of conditions and the following disclaimer in the
**       documentation and/or other materials provided with the distribution.
**     * Neither the name of the copyright holder nor the
**       names of its contributors may be used to endorse or promote products
**       derived from this software without specific prior written permission.
**
** THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
** ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
** WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
** DISCLAIMED. IN NO EVENT SHALL MATTHEW CONTE BE LIABLE FOR ANY
** DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
** (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
** LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND
** ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
** (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
** SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
*/
```

### UBSAN runtime — BSD-2-Clause

[Source notice](https://github.com/espressif/esp-idf/blob/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/esp_system/ubsan.c).

```text
// Copyright (c) 2016, Linaro Limited
// Modified for HelenOS use by Jiří Zárevúcky.
// Adaptations for ESP-IDF Copyright (c) 2020 Espressif Systems (Shanghai) Co. Ltd.
//
// Redistribution and use in source and binary forms, with or without
// modification, are permitted provided that the following conditions are met:
//
// 1. Redistributions of source code must retain the above copyright notice,
// this list of conditions and the following disclaimer.
//
// 2. Redistributions in binary form must reproduce the above copyright notice,
// this list of conditions and the following disclaimer in the documentation
// and/or other materials provided with the distribution.
//
// THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
// AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
// IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
// ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
// LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
// CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
// SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
// INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
// CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
// ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
// POSSIBILITY OF SUCH DAMAGE.
```

### Fast PBKDF2 — CC0-1.0

[Source notice](https://github.com/espressif/esp-idf/blob/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/wpa_supplicant/src/crypto/fastpbkdf2.c); [CC0 legal text](https://creativecommons.org/publicdomain/zero/1.0/legalcode).

```text
/*
 * SPDX-FileCopyrightText: 2015 Joseph Birr-Pixton <jpixton@gmail.com>
 *
 * SPDX-License-Identifier: CC0-1.0
 */

/*
 * fast-pbkdf2 - Optimal PBKDF2-HMAC calculation
 * Written in 2015 by Joseph Birr-Pixton <jpixton@gmail.com>
 *
 * To the extent possible under law, the author(s) have dedicated all
 * copyright and related and neighboring rights to this software to the
 * public domain worldwide. This software is distributed without any
 * warranty.
 *
 * You should have received a copy of the CC0 Public Domain Dedication
 * along with this software. If not, see
 * <http://creativecommons.org/publicdomain/zero/1.0/>.
 */
```

### Xtensa headers and libhal — MIT

[Representative Xtensa header](https://github.com/espressif/esp-idf/blob/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/xtensa/include/xtensa/corebits.h); individual source headers take precedence.

```text
/*
 * Copyright (c) 2005-2011 Tensilica Inc.
 *
 * Permission is hereby granted, free of charge, to any person obtaining
 * a copy of this software and associated documentation files (the
 * "Software"), to deal in the Software without restriction, including
 * without limitation the rights to use, copy, modify, merge, publish,
 * distribute, sublicense, and/or sell copies of the Software, and to
 * permit persons to whom the Software is furnished to do so, subject to
 * the following conditions:
 *
 * The above copyright notice and this permission notice shall be included
 * in all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
 * EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
 * MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
 * IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
 * CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
 * TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
 * SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
 */
```

Libhal notice from the IDF copyright inventory:

Copyright (c) 2003, 2006, 2010 Tensilica Inc.

Permission is hereby granted, free of charge, to any person obtaining
a copy of this software and associated documentation files (the
"Software"), to deal in the Software without restriction, including
without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to
the following conditions:

The above copyright notice and this permission notice shall be included
in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
