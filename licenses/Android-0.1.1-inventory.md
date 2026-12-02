# Android 0.1.1 dependency evidence

APK SHA-256: `7731535301fc60588f6af6e2bb45564f5a4688fcd8f4feba66a57268989262ac` (versionCode 3). The table records the 75 version markers actually shipped in the APK. It is not a resolved runtime dependency graph: Java/Kotlin artifacts without markers, native library origins, and file-level notices need further verification. One AndroidX marker contains Gradle task text rather than a version.

| Packaged marker | Reported version |
| --- | --- |
| androidx.activity_activity-compose | 1.12.3 |
| androidx.activity_activity-ktx | 1.12.3 |
| androidx.activity_activity | 1.12.3 |
| androidx.annotation_annotation-experimental | 1.4.1 |
| androidx.appcompat_appcompat-resources | 1.1.0 |
| androidx.appcompat_appcompat | 1.1.0 |
| androidx.arch.core_core-runtime | task ':arch:core:core-runtime:writeVersionFile' property 'version' |
| androidx.autofill_autofill | 1.0.0 |
| androidx.camera_camera-camera2 | 1.4.2 |
| androidx.camera_camera-core | 1.4.2 |
| androidx.camera_camera-lifecycle | 1.4.2 |
| androidx.camera_camera-video | 1.4.2 |
| androidx.camera_camera-view | 1.4.2 |
| androidx.compose.animation_animation-core | 1.11.1 |
| androidx.compose.animation_animation | 1.11.1 |
| androidx.compose.foundation_foundation-layout | 1.11.1 |
| androidx.compose.foundation_foundation | 1.11.1 |
| androidx.compose.material3_material3 | 1.4.0 |
| androidx.compose.material_material-ripple | 1.11.1 |
| androidx.compose.runtime_runtime-annotation | 1.11.1 |
| androidx.compose.runtime_runtime-retain | 1.11.1 |
| androidx.compose.runtime_runtime-saveable | 1.11.1 |
| androidx.compose.runtime_runtime | 1.11.1 |
| androidx.compose.ui_ui-geometry | 1.11.1 |
| androidx.compose.ui_ui-graphics | 1.11.1 |
| androidx.compose.ui_ui-text | 1.11.1 |
| androidx.compose.ui_ui-unit | 1.11.1 |
| androidx.compose.ui_ui-util | 1.11.1 |
| androidx.compose.ui_ui | 1.11.1 |
| androidx.core_core-ktx | 1.16.0 |
| androidx.core_core-viewtree | 1.0.0 |
| androidx.core_core | 1.16.0 |
| androidx.cursoradapter_cursoradapter | 1.0.0 |
| androidx.customview_customview-poolingcontainer | 1.0.0 |
| androidx.customview_customview | 1.0.0 |
| androidx.documentfile_documentfile | 1.0.0 |
| androidx.drawerlayout_drawerlayout | 1.0.0 |
| androidx.dynamicanimation_dynamicanimation | 1.0.0 |
| androidx.emoji2_emoji2 | 1.4.0 |
| androidx.exifinterface_exifinterface | 1.3.2 |
| androidx.fragment_fragment | 1.1.0 |
| androidx.graphics_graphics-path | 1.0.1 |
| androidx.interpolator_interpolator | 1.0.0 |
| androidx.legacy_legacy-support-core-utils | 1.0.0 |
| androidx.lifecycle_lifecycle-livedata-core-ktx | 2.9.4 |
| androidx.lifecycle_lifecycle-livedata-core | 2.9.4 |
| androidx.lifecycle_lifecycle-livedata | 2.9.4 |
| androidx.lifecycle_lifecycle-process | 2.9.4 |
| androidx.lifecycle_lifecycle-runtime-compose | 2.9.4 |
| androidx.lifecycle_lifecycle-runtime-ktx | 2.9.4 |
| androidx.lifecycle_lifecycle-runtime | 2.9.4 |
| androidx.lifecycle_lifecycle-viewmodel-ktx | 2.9.4 |
| androidx.lifecycle_lifecycle-viewmodel-savedstate | 2.9.4 |
| androidx.lifecycle_lifecycle-viewmodel | 2.9.4 |
| androidx.loader_loader | 1.0.0 |
| androidx.localbroadcastmanager_localbroadcastmanager | 1.0.0 |
| androidx.navigationevent_navigationevent-compose | 1.0.2 |
| androidx.navigationevent_navigationevent | 1.0.2 |
| androidx.print_print | 1.0.0 |
| androidx.profileinstaller_profileinstaller | 1.4.0 |
| androidx.savedstate_savedstate-compose | 1.3.2 |
| androidx.savedstate_savedstate-ktx | 1.3.2 |
| androidx.savedstate_savedstate | 1.3.2 |
| androidx.startup_startup-runtime | 1.1.1 |
| androidx.tracing_tracing-ktx | 1.2.0 |
| androidx.tracing_tracing | 1.2.0 |
| androidx.transition_transition | 1.6.0 |
| androidx.vectordrawable_vectordrawable-animated | 1.1.0 |
| androidx.vectordrawable_vectordrawable | 1.1.0 |
| androidx.versionedparcelable_versionedparcelable | 1.1.1 |
| androidx.viewpager_viewpager | 1.0.0 |
| androidx.window_window-core | 1.5.0 |
| androidx.window_window | 1.5.0 |
| kotlinx_coroutines_android | 1.11.0 |
| kotlinx_coroutines_core | 1.11.0 |

## Native libraries

- `lib/arm64-v8a/libandroidx.graphics.path.so`: `41e9a793c43a0f4fddb19e33f346bace464f30f888ba7b9eaf96294ea115bfb6`
- `lib/arm64-v8a/libimage_processing_util_jni.so`: `3e0071afcdc7e321f839e196d266014182f18d0988e4455acc9857a085b2184e`
- `lib/arm64-v8a/libsurface_util_jni.so`: `ee3f0d56f81cc0a301db32dc4fd51274c3216733b4c40172768e38bc5049a265`
- `lib/armeabi-v7a/libandroidx.graphics.path.so`: `41399eba6fc2a60f6f14642375c1824f3cf25eb8fec7397d753730a3ceda3e2b`
- `lib/armeabi-v7a/libimage_processing_util_jni.so`: `e48e356bbe1902ae9a66178a4a0141c993b82ee9f70dde52ad83e4af3eca984f`
- `lib/armeabi-v7a/libsurface_util_jni.so`: `f110d6a305fef5be5664d58cfb054366b002bc516066b4ec880c38a68428756f`
- `lib/x86/libandroidx.graphics.path.so`: `eb0570b41fd3bff25d8204a967c03bd7550719e768b791f680cc40cbe35f29af`
- `lib/x86/libimage_processing_util_jni.so`: `f5bdd537631cce21ad038a6737775540a7aef1f5a3d1fdc26c469f6c1ae73010`
- `lib/x86/libsurface_util_jni.so`: `6b5d033063bc125d99706f14f0ded08b3f0058f53f5a3d17d134e7d2ea75db11`
- `lib/x86_64/libandroidx.graphics.path.so`: `4e56c996f13670e70082658de7880c4020eabf4f25e43387f88ed78a713fc9f0`
- `lib/x86_64/libimage_processing_util_jni.so`: `676e3e280c10dcb9b71ef5bb727552610dc73c7ec85af54c7c898f82785c33d7`
- `lib/x86_64/libsurface_util_jni.so`: `cd425e10a365fb3695e53f1e46227d44d89f14854da4f1258ef079c80c752339`

## Notices

- [Exact Apache-2.0 text extracted from the APK](Android-0.1.1-Apache-2.0.txt); five identical copies shipped in AndroidX annotation, collection, collection-ktx, lifecycle-common and lifecycle-common-java8 metadata.
- Kotlin coroutines 1.11.0: [licence](Kotlinx-coroutines-1.11.0-LICENSE.txt) and [NOTICE](Kotlinx-coroutines-1.11.0-NOTICE.txt) from upstream commit `8564f65764d3d05893cec026c6e94250e2b23874`.

See the [main notice index](../THIRD_PARTY_NOTICES.md) for audit status. Do not treat this inventory as exhaustive.

## Maven verification

[Machine-readable evidence](Android-0.1.1-maven-evidence.json) records official Maven coordinates, downloaded POM/AAR SHA-256 digests and native-entry comparisons. All 74 usable version markers have matching POMs; each declares Apache-2.0, and CameraX camera-core 1.4.2 additionally declares bundled libyuv (BSD-3-Clause). The remaining core-runtime marker contains task text rather than a version. All 12 shipped native files byte-match their upstream AAR entries: AndroidX graphics-path 1.0.1 supplies `libandroidx.graphics.path.so` (four ABIs), CameraX camera-core 1.4.2 supplies `libimage_processing_util_jni.so` and `libsurface_util_jni.so` (four ABIs each). Include [libyuv BSD terms](libyuv-LICENSE.txt) and [patent grant](libyuv-PATENTS.txt) from upstream. The exact vendored libyuv revision and any additional static toolchain-runtime/file-level terms remain to be established. This evidence does not establish the resolved graph or exact versions of unmarked Java/Kotlin artifacts.
