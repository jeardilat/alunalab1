# -*- coding: utf-8 -*-
{
    'name': 'Gestión de Planillas Diarias',
    'version': '20.0.1.0.0',
    'summary': 'Registro diario de planillas por conductor con bloqueo por preoperacional, cálculo automático de tarifas por contrato y producción por vehículo',
    'category': 'Operations/Fleet',
    'author': 'Tu Empresa',
    'depends': [
        'base',
        'mail',
        'web',
        'fleet',
        'gestion_contratos',
        'gestion_vehiculos',
        'gestion_contactos',
        'gestion_operativa',
    ],
    'data': [
        'security/ir.access.csv',
        'report/planilla_report.xml',
        'views/planilla_views.xml',
        'views/planilla_portal_templates.xml',
        'views/vehiculo_inherit_views.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
