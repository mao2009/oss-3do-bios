# oss-3do-bios

[![CI](https://github.com/mao2009/oss-3do-bios/actions/workflows/ci.yml/badge.svg)](https://github.com/mao2009/oss-3do-bios/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Sponsor](https://img.shields.io/badge/sponsor-GitHub%20Sponsors-pink)](https://github.com/sponsors/mao2009)

3DOプラットフォーム向けのオープンソースBIOSです。

*Preserving the past. Building an open future.*

**Language:** [English](README.md) | 日本語

## 概要

`oss-3do-bios` は、3DOプラットフォーム向けの独立したMITライセンスのブートROMです。
ハードウェアを初期化し、ディスクを読み取り、ディスク上に収録されたオペレーティングシステムをロードして制御を渡します。

このプロジェクトが実装するのはブートROMです。Portfolio を含まず、独自のオペレーティングシステムも提供しません。実施した検査では、プロプライエタリなBIOS・ブートROM・ゲームデータの混入を示す証拠は確認されませんでした。公式メーカー製品ではありません。

## このプロジェクトの目的

- 3DOプラットフォームを、オープンで検査可能なファームウェアとして保存・研究できるようにする。
- ソースからビルド可能な、独立開発のMITライセンスブートROMを提供する。
- 挙動とテストを透明にし、エミュレーターや開発ワークフローの改善に役立てる。
- 将来の保守と研究のために、ブート経路を理解しやすい形で維持する。

## 設計方針

- 独立したMITファームウェアであり、小売BIOSのコピーではありません。
- **RSA署名ゲートなし。** 署名済みディスク、未署名ディスク、homebrew を受け入れます。これは欠落ではなく意図的な設計判断です。ブートROMはディスク内容を認証せず、セキュアブートも提供しません。RSA関連サービスは成功を返す互換スタブです。データ安全性検査（境界、オーバーフロー、ヘッダ、転送長、破損データ）は署名確認とは独立して実装します。
- 実機3DOおよび互換機を対象とします。エミュレーター固有の回避策をBIOSに入れません。エミュレーターの不具合は原則としてエミュレーター側で修正します。
- 1 MiB ROMイメージ。漢字ROMは外部の任意アセットです。
- ここでは実機は利用できません: `HARDWARE_UNVERIFIED`。

## 主な機能

- ソースからビルドできる 1 MiB ブートROMイメージ。
- ビルド時の ARM60 / ARMv3 命令サブセット検査。
- CD-ROM（XBUS/MEI）転送、ボリュームラベル解析、RomTag解析。
- ディスクOS / コンポーネントのロード、再配置、カーネルハンドオフ。
- スプラッシュロゴ表示。
- マルチディスク対応ゲームのサポート: ディスク交換の後にエミュレーターがリセットすると継続できた記録がある（リセットなしのシームレス交換は主張しない）。NVRAM保持。
- オープンソース漢字ROMのビルド基盤（Shinonomeベース、外部の任意アセット）。
- RSA署名ゲートなし（意図的な設計）: 署名済みディスク、未署名ディスク、homebrew を受け入れます。ブートROMはディスク内容を認証せず、セキュアブートも提供しません。

## 現在の状況

本プロジェクトは開発中です。互換性は改善していますが、すべての用途を完全に置き換えるものではありません。

| 項目 | 状態 |
| --- | --- |
| 1 MiB ROMイメージのビルド | 対応 |
| ARM60/ARMv3 命令サブセット検査 | 対応 |
| CD-ROM（XBUS/MEI）転送 | 対応（エミュレーターで検証） |
| ボリュームラベル + RomTag解析 | 対応 |
| ディスクOS / コンポーネントのロードと再配置 | 対応 |
| カーネルハンドオフ（`r6`/`r7`/`r8` ABI） | 対応 |
| スプラッシュロゴ表示 | 対応（5DOで確認） |
| ディスクOSのシェル起動（5DO） | 対応 |
| 市販コンテンツ起動の検証（5DO） | 限定的に確認（[Status](docs/STATUS.md) 参照） |
| 市販コンテンツ起動/FMVの検証（Opera、非改変ベースコア） | 限定的に確認（[Status](docs/STATUS.md) 参照） |
| マルチディスク対応 / ディスク交換後の継続 | 過去にOwner手動で実用受入（Phase 3）。自動証拠は部分的。最新main OSS BIOS（7bf65d6）で限定再検証: 5DO 1.27.0 は交換のみ（リセットなし）ではプロンプトで停止し継続せず。5DO でNVRAMを保持した分割プロセス再起動では継続らしき挙動を確認。Opera fork（`mao2009/opera-libretro` ff400465, PR #21 自動リセット）は交換時の自動リセットを観測したが、この回では自動リセット後の継続は確認できず。upstream `libretro/opera-libretro` ad9d717 にはこの自動リセットは含まれない。リセットなしのシームレス交換は主張しません。 |
| ゲーム内セーブ/ロード・NVRAM内容 | 過去にOwner手動で実用受入（Phase 3）。自動証拠は部分的（実行をまたぐNVRAM保持は観測） |
| RePlay3DO 互換性 | 一部対応（OS起動初期までは進行。XBUS割り込み/完了挙動まわりに阻害要因あり） |
| 実機 | 未検証（`HARDWARE_UNVERIFIED`） |

詳細な証拠ベースの状況は [docs/STATUS.md](docs/STATUS.md) と
[Compatibility](docs/COMPATIBILITY.md) を参照してください。

## エミュレーター互換性

| エミュレーター | 状態 | 備考 |
| --- | --- | --- |
| 5DO | 現時点で最も証拠がある | ディスクOS起動と限定的な市販コンテンツ起動の検証を確認。一部シナリオは未検証。 |
| Opera（opera-libretro、非改変ベースコア） | 限定的に確認 | STATUS記載の特定の非改変ベースコアで、ディスクOS起動と限定的な市販コンテンツ起動/FMVを確認。広い互換性は未検証。 |
| RePlay3DO | 一部対応 | OS起動の初期段階までは進むが、XBUS割り込み/完了挙動まわりに阻害要因あり（詳細はSTATUS/REPLAY3DO-HANDOFF参照）。 |

挙動はエミュレーターやコアの版によって異なります。ディスク交換後の継続にはエミュレーターが提供するリセットが必要です。この回では `mao2009/opera-libretro` fork（PR #21, ff400465）で交換時の自動リセットを観測しましたが、upstream `libretro/opera-libretro`（ad9d717）にはその自動リセットは含まれません。5DO 1.27.0 CLI は交換時に自動リセットせず、セッション内の手動リセットCLIコマンドもなく、NVRAMを保持した分割プロセス再起動のみを観測しました。RePlay3DOでは未検証です。詳細と制限は
[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) を参照してください。

## はじめかた

### 必要なもの

- `arm-none-eabi-gcc`（binutils + newlib）
- `make`
- `python3`

### ビルド

```sh
make          # build/oss-3do-bios.bin (1 MiB) と SHA-256 を生成
make size     # セクションサイズ表示
make disasm   # 逆アセンブル
make clean
```

ツールチェーンのプレフィックスは既定で `arm-none-eabi-` です。別の場所にある場合は
Makefile の `TOOLCHAIN` を上書きしてください。

### ROMの使い方

`build/oss-3do-bios.bin` を対応エミュレーター（例: 5DO、RePlay3DO）のBIOSとして読み込み、3DOディスクを起動します。小売BIOSは使用しません。

詳細は [Getting Started](docs/GETTING_STARTED.md) を参照してください。

## ダウンロード

現時点でビルド済みリリースバイナリはありません。`make` でソースからビルドしてください。

## ドキュメント

- [Getting Started](docs/GETTING_STARTED.md)
- [Compatibility](docs/COMPATIBILITY.md)
- [FAQ](docs/FAQ.md)
- [Documentation Index](docs/INDEX.md)
- [Status / Evidence](docs/STATUS.md)
- [Boot / Contract](docs/BOOT.md)
- [Kanji ROM](docs/KANJI.md)
- [Privacy / Publication Rules](docs/PRIVACY.md)
- [Provenance](docs/PROVENANCE.md)

## Webサイト

プロジェクトWebサイト（GitHub Pagesソース）: [`website/`](website/)  
公開URL: リポジトリのPages設定がOwnerにより有効化された後に公開されます。

## 既知の制限

- 実機は未検証です（`HARDWARE_UNVERIFIED`）。
- 互換性は未完成であり、すべてのゲームやシナリオに対応しているわけではありません。
- マルチディスク対応ゲームのサポートはPhase 3の記録（docs/CD_BOOT_COMPAT_PHASE3.md）でOwner手動の実用受入があります。自動証拠は部分的で、網羅的な保証は主張しません。最新main OSS BIOS（7bf65d6）での限定再検証: 5DO 1.27.0 は交換のみ（リセットなし）ではディスク交換プロンプトで停止。NVRAMを保持した5DO分割プロセス再起動では継続らしき挙動を確認（セッション内手動リセットではなく、5DO CLIにセッション内リセットコマンドはない）。`mao2009/opera-libretro` fork（PR #21, ff400465）では交換時の自動リセットを観測したが、自動リセット後の継続はこの回では確認できなかった。upstream `libretro/opera-libretro` ad9d717 にはこの自動リセットは含まれない。順序は「ディスク交換 → エミュレーターのリセット → 継続/再開」。リセットなしのシームレス交換は主張しない。リセットはBIOSではなくエミュレーター提供。RePlay3DO/実機は未検証。Ownerはマルチディスクのディスク交換についても手動テストを行い、テストした範囲では問題は報告されなかった（手順・エミュレーター/版・リセットの有無や関与・タイトル数は記録されていない）。
- RePlay3DO ではOS起動初期以降にXBUS割り込み/完了挙動まわりの阻害要因があります（原因の詳細は変わり得るため技術文書を参照）。
- エミュレーター固有の回避策はBIOSに入れません。エミュレーターの不具合は原則としてエミュレーター側で修正します。
- 本ブートROMはRSA署名認証を実装しません（設計上）。

## コントリビュート

コントリビュートを歓迎します。IssueやPull Requestを作成する前に
[CONTRIBUTING.md](CONTRIBUTING.md) を確認してください。

本プロジェクトでは互換性証拠を慎重に扱います。個人情報、非公開の媒体識別子、商用ゲームタイトル、著作権のあるゲーム素材を公開コントリビュートに含めないでください。
[docs/PRIVACY.md](docs/PRIVACY.md) を参照してください。

## ライセンス

MIT。 [LICENSE](LICENSE) を参照してください。

コード/アセットの由来と第三者通知は [docs/PROVENANCE.md](docs/PROVENANCE.md) と
[docs/THIRD_PARTY.md](docs/THIRD_PARTY.md) を参照してください。

## 支援

このプロジェクトが役立つ場合は、GitHub Sponsors で開発を支援できます。

- https://github.com/sponsors/mao2009

支援は、オープンソース開発の継続、互換性改善、検証、ドキュメント維持に役立ちます。
スポンサーシップは、特定の機能・期限・ハードウェア対応結果を保証するものではありません。
