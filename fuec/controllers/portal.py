# -*- coding: utf-8 -*-
from odoo import fields, http
from odoo.exceptions import AccessError, MissingError
from odoo.http import request
from odoo.addons.portal.controllers.portal import CustomerPortal


class FuecPortalController(CustomerPortal):
    """Controlador del Portal para verificar y descargar un FUEC mediante su token de acceso."""

    @http.route(['/my/fuec/<int:fuec_id>'], type='http', auth='public', website=True)
    def portal_fuec_detail(self, fuec_id, access_token=None, report_type=None, download=False, **kw):
        """Valida el access_token y muestra la ficha de verificación del FUEC (o descarga su PDF)."""
        try:
            fuec_sudo = self._document_check_access(
                'fuec.fuec',
                fuec_id,
                access_token=access_token,
            )
        except (AccessError, MissingError):
            return request.redirect('/my')

        # Si el enlace solicita el PDF (desde el botón "Descargar PDF" del portal)
        if report_type in ('html', 'pdf', 'text'):
            download_flag = str(download).lower() in ('1', 'true', 'yes')
            return self._show_report(
                model=fuec_sudo,
                report_type=report_type,
                report_ref='fuec.action_report_fuec',
                download=download_flag,
            )

        today = fields.Date.context_today(fuec_sudo)
        is_date_expired = bool(fuec_sudo.expiration_date and fuec_sudo.expiration_date < today)

        values = {
            'fuec': fuec_sudo,
            'company': fuec_sudo.company_id or request.env.company,
            'page_name': 'fuec_detail',
            'is_date_expired': is_date_expired,
            'token': access_token,
        }
        return request.render('fuec.portal_fuec_page', values)
