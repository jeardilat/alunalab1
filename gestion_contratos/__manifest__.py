# -*- coding: utf-8 -*-
{
    'name': 'Gestión de Contratos',
    'version': '20.0.1.2.0',
    'summary': 'Gestión centralizada de contratos con horario base pactado, catálogo dinámico de ítems (Sumar/Mermar/Informativo) y configuración del portal conductor',
    'category': 'Operations/Fleet',
    'author': 'Tu Empresa',
    'depends': [
        'base',
        'mail',
    ],
    'data': [
        'security/ir.access.csv',
        'data/contrato_tipo_data.xml',
        'data/contrato_item_data.xml',
        'data/ir_cron_data.xml',
        'views/contrato_views.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
