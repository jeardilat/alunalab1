# -*- coding: utf-8 -*-
{
    'name': 'Gestión de Contratos y Tarifas',
    'version': '20.0.1.0.0',
    'summary': 'Módulo maestro de contratos comerciales, tipos, etiquetas, consecutivos FUEC por contrato y cuadros tarifarios de facturación por servicio',
    'category': 'Operations/Fleet',
    'author': 'Tu Empresa',
    'depends': [
        'base',
        'mail',
    ],
    'data': [
        'security/ir.access.csv',
        'data/contrato_tipo_data.xml',
        'data/ir_cron_data.xml',
        'views/contrato_views.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
