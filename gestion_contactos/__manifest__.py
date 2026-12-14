# -*- coding: utf-8 -*-
{
    'name': 'Gestión de Contactos Operativos',
    'version': '20.0.1.0.0',
    'summary': 'Control integral de conductores, propietarios y adultos acompañantes con vigencias, contadores OWL 3 y sincronización a Contactos',
    'category': 'Operations/Fleet',
    'author': 'Tu Empresa',
    'depends': [
        'base',
        'mail',
        'fleet',
        'gestion_vehiculos',
    ],
    'data': [
        'security/ir.access.csv',
        'data/partner_tags_data.xml',
        'data/documento_tipo_data.xml',
        'data/ir_cron_data.xml',
        'views/gestion_contacto_views.xml',
        'views/res_partner_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'gestion_contactos/static/src/scss/contacto_widgets.scss',
            'gestion_contactos/static/src/js/contacto_docs_kpi.js',
            'gestion_contactos/static/src/xml/contacto_docs_kpi.xml',
        ],
    },
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
