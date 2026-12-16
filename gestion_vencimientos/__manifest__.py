# -*- coding: utf-8 -*-
{
    'name': 'Tablero Unificado de Vencimientos',
    'version': '20.0.1.0.0',
    'summary': 'Panel gráfico híbrido (XML nativo + Dona SVG OWL 3 + Panel lateral), reporte PDF ejecutivo y cron diario',
    'category': 'Operations/Fleet',
    'author': 'Tu Empresa',
    'depends': [
        'base',
        'web',
        'gestion_contratos',
        'gestion_vehiculos',
        'gestion_contactos',
        'fuec',
    ],
    'data': [
        'security/ir.access.csv',
        'data/config_data.xml',
        'data/ir_cron_data.xml',
        'report/vencimientos_report_templates.xml',
        'views/vencimientos_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'gestion_vencimientos/static/src/scss/vencimientos_dashboard.scss',
            'gestion_vencimientos/static/src/js/vencimientos_dashboard.js',
            'gestion_vencimientos/static/src/xml/vencimientos_dashboard.xml',
            'gestion_vencimientos/static/src/js/vencimientos_panel.js',
            'gestion_vencimientos/static/src/xml/vencimientos_panel.xml',
        ],
    },
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
