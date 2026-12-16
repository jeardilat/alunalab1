# -*- coding: utf-8 -*-
{
    'name': 'Gestión Integral de Vehículos',
    'version': '20.0.1.0.0',
    'summary': 'Expediente vehicular, control documental y vencimientos conectado con Flota y FUEC',
    'category': 'Operations/Fleet',
    'author': 'Tu Empresa',
    'depends': [
        'base',
        'mail',
        'fleet',
        'gestion_contratos',
    ],
    'data': [
        'security/ir.access.csv',
        'data/catalog_data.xml',
        'data/ir_cron_data.xml',
        'views/vehiculo_expediente_views.xml',
        'views/contrato_inherit_views.xml',
        'views/catalogs_views.xml',
        'views/fleet_vehicle_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'gestion_vehiculos/static/src/scss/vehiculo_kpi.scss',
            'gestion_vehiculos/static/src/js/vehiculo_docs_kpi.js',
            'gestion_vehiculos/static/src/xml/vehiculo_docs_kpi.xml',
        ],
    },
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
