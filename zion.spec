# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec do Zion System — gera dist/ZionSystem.exe (onefile, windowed)."""
import os

# Dados do python-escpos (ex. capabilities.json): sem eles o import do
# escpos levanta FileNotFoundError dentro do .exe e o app morre ao abrir
# (bug da v1.4.0, corrigido na v1.4.1). O try/except mantém o spec
# importável mesmo onde o escpos não está instalado (ex. lint local).
try:
    from PyInstaller.utils.hooks import collect_data_files
    _escpos_datas = collect_data_files('escpos')
except Exception:
    _escpos_datas = []

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('zion/assets/capa_zion.png', 'zion/assets')] + _escpos_datas,
    hiddenimports=[
        'zion',
        'zion.import_products',
        'zion.observability',
        'zion.ui',
        'zion.ui.app',
        'zion.ui.login',
        'zion.ui.pdv',
        'zion.ui.dashboard',
        'zion.ui.cadastros',
        'zion.ui.estoque',
        'zion.ui.importacao',
        'openpyxl',
        'openpyxl.cell',
        'openpyxl.workbook',
        'openpyxl.worksheet',
        'openpyxl.utils',
        'zion.ui.financeiro',
        'zion.ui.fidelidade',
        'zion.sync',
        'zion.ui.sincronizacao',
        'zion.ui.caixa',
        'zion.ui.observabilidade',
        'zion.ui.configuracoes',
        'zion.ui.widgets',
        'zion.hardware',
        'zion.hardware.scale',
        'zion.hardware.printer',
        'zion.hardware.tef',
        'escpos',
        'escpos.printer',
        'escpos.capabilities',
        'escpos.exceptions',
        'escpos.magicencode',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='ZionSystem',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
