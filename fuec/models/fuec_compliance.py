# -*- coding: utf-8 -*-
import logging
import math
import re
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, Command, fields, models, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

COLOMBIA_TZ = ZoneInfo('America/Bogota')

# Expresión regular estricta: exactamente 4 dígitos numéricos (ej. 0001 a 9999)
CONTRACT_NUMBER_REGEX = re.compile(r'^\d{4}$')

# Expresiones para limpiar cualquier URL de Odoo pegada por accidente en el campo Dirección
ODOO_URL_IN_STREET_RE = re.compile(r'https?://[^\s]*?odoo\.com/odoo/[a-z0-9._/-]+/\d+', re.IGNORECASE)
GENERIC_URL_IN_STREET_RE = re.compile(r'https?://\S+', re.IGNORECASE)

# Altura CSS objetivo calibrada exactamente para 1 hoja Carta (Letter) en wkhtmltopdf.
# Medición real de 1 hoja Carta completa = ~1313px CSS.
# Con 1215px CSS se cubre ~92-94% de la hoja Carta y se garantiza que NUNCA pase a hoja 2.
PDF_TARGET_CSS_PX = 1215.0


class GestionContratoFourDigitsInherit(models.Model):
    """Exige que todo contrato tenga un Número de Contrato obligatorio de exactamente 4 dígitos numéricos."""
    _inherit = 'gestion.contrato'

    contract_number = fields.Char(
        string='Número de Contrato (4 dígitos)',
        required=True,
        tracking=True,
        help='Obligatorio: exactamente 4 dígitos numéricos (ej. 0001 a 9999) para generar el código FUEC de 21 dígitos.',
    )

    @api.onchange('contract_number')
    def _onchange_contract_number_clean(self):
        if self.contract_number:
            self.contract_number = self.contract_number.strip()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if isinstance(vals.get('contract_number'), str):
                vals['contract_number'] = vals['contract_number'].strip()
        return super().create(vals_list)

    def write(self, vals):
        if isinstance(vals.get('contract_number'), str):
            vals = dict(vals, contract_number=vals['contract_number'].strip())
        return super().write(vals)

    @api.constrains('contract_number')
    def _check_contract_number_four_digits(self):
        for rec in self:
            val = (rec.contract_number or '').strip()
            if not CONTRACT_NUMBER_REGEX.fullmatch(val):
                raise ValidationError(
                    _('El Número de Contrato debe tener exactamente 4 dígitos numéricos (ni menos ni más, ej. 0001 a 9999). '
                      'Valor ingresado en "%(name)s": "%(val)s".') % {
                        'name': rec.name or _('Contrato'),
                        'val': val or _('Vacío'),
                    }
                )


class FuecComplianceAndPdfInherit(models.Model):
    """
    Cierre integral del módulo FUEC:
    1) Motor dinámico del PDF calibrado exactamente a 1 sola hoja Carta (~92-94% de llenado, cero salto a hoja 2).
    2) Envío de copia PDF al propietario del vehículo (automático al activar + Acción de Servidor manual/masiva).
    3) Validación de Adulto Acompañante obligatorio en contratos de tipo Escolar.
    """
    _inherit = 'fuec.fuec'

    owner_copy_sent = fields.Boolean(
        string='Copia Enviada al Propietario',
        default=False,
        readonly=True,
        copy=False,
        tracking=True,
    )
    owner_copy_sent_date = fields.Datetime(
        string='Fecha Envío Propietario',
        readonly=True,
        copy=False,
    )
    owner_copy_email = fields.Char(
        string='Correo Propietario Notificado',
        readonly=True,
        copy=False,
    )

    # -------------------------------------------------------------------------
    # 1. LIMPIEZA DE DATOS DE CONTACTO DE LA EMPRESA Y MÉTRICAS 1 HOJA CARTA
    # -------------------------------------------------------------------------
    def _get_clean_company_contact(self):
        """
        Devuelve los datos de contacto de la empresa limpios para imprimir en el pie del FUEC,
        eliminando cualquier URL pegada por error en el campo Dirección (street).
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        raw_street = (company.street or '').strip()
        clean_street = ODOO_URL_IN_STREET_RE.sub(' ', raw_street)
        clean_street = GENERIC_URL_IN_STREET_RE.sub(' ', clean_street)
        clean_street = re.sub(r'\s+', ' ', clean_street).strip(' ,-')

        city_parts = [p.strip() for p in (company.city, company.state_id.name if company.state_id else '') if p and p.strip()]
        address_line = clean_street
        if city_parts:
            city_txt = ', '.join(city_parts)
            address_line = f'{clean_street} - {city_txt}' if clean_street else city_txt

        return {
            'email': (company.email or '').strip(),
            'address': address_line,
            'phone': (company.phone or '').strip(),
            'website': (company.website or '').strip(),
        }

    def _get_pdf_layout_metrics(self):
        """
        Calcula tamaños de logos, fuentes y rellenos para llenar exactamente 1 hoja tamaño Carta
        (~91-94% de los ~1313px CSS reales disponibles en wkhtmltopdf), garantizando que el
        bloque de Seguridad y la nota legal Ley 527 jamás se dividan a una segunda hoja.
        """
        self.ensure_one()
        company = self.company_id or self.env.company

        has_relevo = bool(self.replaced_fuec_id or self.state == 'relevado')
        has_safety = bool(company.fuec_safety_recommendations or company.fuec_emergency_lines)

        objeto_len = len((self.contract_type_id.name or '') + (self.contrato_id.name or ''))
        route_len = len((self.origin_destination or '').strip())
        relevo_len = len(self.relevo_reason or '') if self.replaced_fuec_id else (90 if self.state == 'relevado' else 0)
        safety_len = len(company.fuec_safety_recommendations or '') + len(company.fuec_emergency_lines or '')

        # 1. Escala dinámica de letra para ORIGEN-DESTINO según su longitud real
        if route_len <= 180:
            route_font_px = 11.8
            chars_per_line = 70
        elif route_len <= 400:
            route_font_px = 11.0
            chars_per_line = 76
        elif route_len <= 720:
            route_font_px = 10.0
            chars_per_line = 84
        elif route_len <= 1150:
            route_font_px = 9.0
            chars_per_line = 94
        else:
            route_font_px = 8.0
            chars_per_line = 106

        route_lines = max(2, math.ceil(max(route_len, 1) / chars_per_line))
        route_text_px = route_lines * (route_font_px * 1.32)

        # 2. Estimación en píxeles CSS reales calibrada contra hoja Carta (~1313px = 100%)
        logos_base_px = 88.0
        titles_base_px = 96.0
        relevo_base_px = 0.0
        if has_relevo:
            rel_lines = max(2, math.ceil((relevo_len + 135) / 106))
            relevo_base_px = min(70.0, rel_lines * 13.5 + 16.0)

        objeto_extra_px = 16.0 if objeto_len > 55 else 0.0
        info_text_px = 7 * 17.5 + objeto_extra_px + route_text_px
        tables_text_px = 11 * 22.5
        footer_base_px = 138.0
        safety_px = min(76.0, max(2, math.ceil(max(safety_len, 1) / 112)) * 13.0 + 16.0) if has_safety else 0.0
        legal_px = 42.0

        base_info_pad = 4.5
        base_table_pad = 6.5
        base_gap = 9.0
        base_pads_px = 16 * base_info_pad + 22 * base_table_pad + 5 * base_gap

        total_base_px = (
            logos_base_px + titles_base_px + relevo_base_px
            + info_text_px + tables_text_px + base_pads_px
            + footer_base_px + safety_px + legal_px
        )
        extra_px = PDF_TARGET_CSS_PX - total_base_px

        # 3. Reparto equilibrado dentro de 1 sola hoja Carta (o compactación si el recorrido es muy extenso)
        if extra_px >= 0:
            add_logo = min(18.0, round(extra_px * 0.12, 1))
            add_info_pad = min(5.5, round((extra_px * 0.28) / 16.0, 1))
            add_table_pad = min(6.5, round((extra_px * 0.46) / 22.0, 1))
            add_footer = min(32.0, round(extra_px * 0.14, 1))

            company_logo_h = int(84 + add_logo * 0.7)
            gov_banner_h = int(68 + add_logo * 0.6)
            info_pad_y = round(base_info_pad + add_info_pad, 1)
            cell_pad_y = round(base_table_pad + add_table_pad, 1)
            driver_pad_y = round(base_table_pad + 1.0 + add_table_pad, 1)
            footer_h = int(footer_base_px + add_footer)
            qr_size = min(118, int(102 + add_footer * 0.45))
            sig_h = min(56, int(46 + add_footer * 0.25))
            section_gap = min(15.0, round(base_gap + add_logo * 0.3, 1))

            base_font = '11.2px'
            title_font = '12.4px'
            sub_font = '11.0px'
            num_font = '22.5px'
            info_font = '11.0px'
            table_font = '10.6px'
            driver_font = '10.0px'
            relevo_font = '9.8px'
            safety_font = '9.0px'
            legal_font = '8.3px'
            route_max_h = '245px'
            relevo_max_h = '70px'
            safety_max_h = '76px'
        else:
            deficit = abs(extra_px)
            tight = deficit > 95.0

            company_logo_h = 64 if tight else 74
            gov_banner_h = 52 if tight else 60
            info_pad_y = 2.4 if tight else 3.4
            cell_pad_y = 3.8 if tight else 5.2
            driver_pad_y = 4.0 if tight else 5.6
            footer_h = 112 if tight else 124
            qr_size = 84 if tight else 94
            sig_h = 34 if tight else 40
            section_gap = 5.5 if tight else 7.5

            base_font = '9.6px' if tight else '10.4px'
            title_font = '10.8px' if tight else '11.6px'
            sub_font = '9.6px' if tight else '10.4px'
            num_font = '18.5px' if tight else '20.5px'
            info_font = '9.5px' if tight else '10.2px'
            table_font = '9.2px' if tight else '9.8px'
            driver_font = '8.8px' if tight else '9.4px'
            relevo_font = '8.6px' if tight else '9.2px'
            safety_font = '8.0px' if tight else '8.5px'
            legal_font = '7.5px' if tight else '7.9px'
            route_max_h = '215px' if tight else '230px'
            relevo_max_h = '56px' if tight else '64px'
            safety_max_h = '62px' if tight else '68px'

        return {
            'base_font': base_font,
            'title_font': title_font,
            'sub_font': sub_font,
            'num_font': num_font,
            'info_font': info_font,
            'route_font': f'{route_font_px}px',
            'table_font': table_font,
            'driver_font': driver_font,
            'relevo_font': relevo_font,
            'safety_font': safety_font,
            'legal_font': legal_font,
            'company_logo_h': f'{company_logo_h}px',
            'gov_banner_h': f'{gov_banner_h}px',
            'qr_size': f'{qr_size}px',
            'sig_h': f'{sig_h}px',
            'footer_h': f'{footer_h}px',
            'info_pad': f'{info_pad_y}px 10px {info_pad_y}px 0',
            'info_val_pad': f'{info_pad_y}px 0',
            'cell_pad': f'{cell_pad_y}px 6px',
            'driver_pad': f'{driver_pad_y}px 5px',
            'footer_pad': '6px 10px',
            'relevo_pad': '5px 8px',
            'safety_pad': '5px 8px',
            'section_gap': f'{section_gap}px',
            'route_max_h': route_max_h,
            'relevo_max_h': relevo_max_h,
            'safety_max_h': safety_max_h,
        }

    # -------------------------------------------------------------------------
    # 2. VALIDACIÓN DE ADULTO ACOMPAÑANTE EN CONTRATOS ESCOLARES
    # -------------------------------------------------------------------------
    def _is_escolar_contract(self):
        self.ensure_one()
        ctype = self.contract_type_id
        if ctype:
            if getattr(ctype, 'requires_adult_companion', False):
                return True
            text = f"{ctype.name or ''} {getattr(ctype, 'code', '') or ''}".lower()
            if 'escolar' in text:
                return True
        return False

    def _get_adult_companion_record(self):
        """Busca el Adulto Acompañante asignado en el Expediente Vehicular o en Fleet Vehicle."""
        self.ensure_one()
        candidates = (
            'adulto_acompanante_id',
            'acompanante_id',
            'adult_companion_id',
            'companion_id',
        )
        for obj in (self.expediente_id, self.vehicle_id):
            if not obj:
                continue
            for fname in candidates:
                if fname in obj._fields and obj[fname]:
                    return obj[fname]
            for fname, field in obj._fields.items():
                if field.type == 'many2one' and ('acompan' in fname or 'companion' in fname):
                    if obj[fname]:
                        return obj[fname]
        return False

    def _validate_escolar_companion(self):
        """Bloquea la activación de FUECs escolares si el vehículo no tiene Adulto Acompañante asignado y activo."""
        for rec in self:
            if rec.state in ('cancelled', 'expired', 'relevado'):
                continue
            if not rec._is_escolar_contract():
                continue
            companion = rec._get_adult_companion_record()
            if not companion:
                raise ValidationError(
                    _('CONTRATO ESCOLAR (Art. 8 Res. 315/2013): El vehículo %(plate)s debe tener asignado '
                      'un Adulto Acompañante en su Expediente Vehicular antes de activar este FUEC.') % {
                        'plate': rec.license_plate or (rec.vehicle_id.display_name if rec.vehicle_id else ''),
                    }
                )
            if 'state' in companion._fields and companion.state and companion.state != 'activo':
                raise ValidationError(
                    _('CONTRATO ESCOLAR: El Adulto Acompañante "%(name)s" asignado al vehículo %(plate)s '
                      'no se encuentra en estado Activo.') % {
                        'name': companion.display_name,
                        'plate': rec.license_plate or '',
                    }
                )

    def _check_vehicle_and_documents(self):
        super()._check_vehicle_and_documents()
        active_recs = self.filtered(lambda r: r.state == 'active')
        if active_recs:
            active_recs._validate_escolar_companion()

    # -------------------------------------------------------------------------
    # 3. ENVÍO DE COPIA PDF AL PROPIETARIO (AUTOMÁTICO + ACCIÓN DE SERVIDOR)
    # -------------------------------------------------------------------------
    def _get_owner_contact_info(self):
        """Devuelve (nombre_propietario, email_propietario) leyendo dinámicamente el Expediente o Vehículo."""
        self.ensure_one()
        candidates = ('owner_id', 'propietario_id', 'owner_partner_id', 'propietario_partner_id')
        owner = False

        for obj in (self.expediente_id, self.vehicle_id):
            if not obj:
                continue
            for fname in candidates:
                if fname in obj._fields and obj[fname]:
                    owner = obj[fname]
                    break
            if not owner:
                for fname, field in obj._fields.items():
                    if field.type == 'many2one' and ('owner' in fname or 'propietario' in fname):
                        if obj[fname]:
                            owner = obj[fname]
                            break
            if owner:
                break

        if not owner:
            return '', ''

        name = getattr(owner, 'name', '') or owner.display_name
        email = (getattr(owner, 'email', '') or '').strip()
        if not email and getattr(owner, 'partner_id', False):
            email = (owner.partner_id.email or '').strip()
        return name, email

    def action_send_owner_copy(self, silent=False):
        """
        Acción de Servidor y envío automático:
        Genera el PDF del FUEC (o el paquete Relevo + Original si es un relevo), lo archiva en
        los adjuntos del Chatter (vía message_post, 100 % compatible Odoo 19/20) y envía correo con
        el PDF adjunto al propietario del vehículo.
        """
        Mail = self.env['mail.mail'].sudo()
        sent_list = []
        skipped_list = []
        failed_list = []

        for rec in self:
            fuec_code = rec.generated_fuec_number or rec.name
            plate = rec.license_plate or (rec.vehicle_id.license_plate if rec.vehicle_id else '—')
            owner_name, owner_email = rec._get_owner_contact_info()

            if not owner_email:
                skipped_list.append(f'{fuec_code} ({plate})')
                rec.message_post(
                    body=Markup(
                        '<p>⚠️ <strong>Copia al propietario pendiente:</strong> '
                        'El vehículo <b>%(plate)s</b> no tiene propietario con correo electrónico registrado.</p>'
                    ) % {'plate': escape(plate)},
                    subtype_xmlid='mail.mt_note',
                )
                continue

            try:
                with self.env.cr.savepoint():
                    if rec.replaced_fuec_id:
                        docs = rec._get_relevo_package_docs()
                        filename, pdf_bytes = rec._render_combined_pdf_pair(docs)
                    else:
                        filename, pdf_bytes = rec._render_single_pdf_pair()

                    note_body = Markup(
                        '<p><strong>📧 Copia de FUEC enviada al propietario</strong><br/>'
                        'Propietario: <b>%(owner)s</b> (%(email)s)<br/>'
                        'Archivo adjunto: <b>%(fname)s</b></p>'
                    ) % {
                        'owner': escape(owner_name or _('Propietario')),
                        'email': escape(owner_email),
                        'fname': escape(filename),
                    }
                    created_atts = rec._post_pdf_attachments_to_chatter(
                        files_list=[(filename, pdf_bytes)],
                        body_html=note_body,
                        link_in_relevo_tab=bool(rec.replaced_fuec_id or rec.relevo_ids),
                    )

                    company = rec.company_id or self.env.company
                    portal_url = rec.portal_full_url or rec.get_portal_url()
                    email_body = Markup(
                        '<div style="font-family: Arial, sans-serif; font-size: 13px; color: #1e293b;">'
                        '<p>Cordial saludo <strong>%(owner)s</strong>,</p>'
                        '<p>Adjunto remitimos copia oficial del Extracto Único de Contrato (FUEC) emitido por '
                        '<strong>%(company)s</strong> para el vehículo de placa <strong>%(plate)s</strong>:</p>'
                        '<ul>'
                        '<li><strong>N° FUEC:</strong> %(code)s</li>'
                        '<li><strong>Contrato:</strong> %(contract)s</li>'
                        '<li><strong>Vigencia:</strong> %(start)s al %(end)s</li>'
                        '<li><strong>Recorrido:</strong> %(route)s</li>'
                        '</ul>'
                        '<p>También puede verificar la validez en línea mediante el portal oficial:<br/>'
                        '<a href="%(url)s">%(url)s</a></p>'
                        '<p style="font-size: 11px; color: #64748b;">'
                        'Mensaje generado automáticamente conforme a la Resolución 6652 de 2019.</p>'
                        '</div>'
                    ) % {
                        'owner': escape(owner_name or _('Propietario')),
                        'company': escape(company.name or ''),
                        'plate': escape(plate),
                        'code': escape(fuec_code),
                        'contract': escape(rec.contrato_id.display_name if rec.contrato_id else (rec.contract_number or '')),
                        'start': escape(rec.issue_date.strftime('%d/%m/%Y') if rec.issue_date else ''),
                        'end': escape(rec.expiration_date.strftime('%d/%m/%Y') if rec.expiration_date else ''),
                        'route': escape(rec.origin_destination or ''),
                        'url': escape(portal_url or ''),
                    }

                    mail_vals = {
                        'subject': _('Copia FUEC N° %(code)s · Vehículo %(plate)s') % {
                            'code': fuec_code,
                            'plate': plate,
                        },
                        'email_from': company.email_formatted or company.email or self.env.user.email_formatted,
                        'email_to': owner_email,
                        'body_html': email_body,
                        'attachment_ids': [Command.link(att.id) for att in created_atts],
                    }
                    mail = Mail.create(mail_vals)
                    mail.send(raise_exception=False)

                    rec.sudo().write({
                        'owner_copy_sent': True,
                        'owner_copy_sent_date': fields.Datetime.now(),
                        'owner_copy_email': owner_email,
                    })
                    sent_list.append(f'{fuec_code} → {owner_email}')
            except Exception:
                _logger.exception('Error enviando copia al propietario para FUEC %s', rec.id)
                failed_list.append(fuec_code)

        if silent:
            return True

        parts = []
        if sent_list:
            parts.append(_('Enviados (%d): %s') % (len(sent_list), ', '.join(sent_list)))
        if skipped_list:
            parts.append(_('Sin correo de propietario (%d): %s') % (len(skipped_list), ', '.join(skipped_list)))
        if failed_list:
            parts.append(_('Con error de envío (%d): %s') % (len(failed_list), ', '.join(failed_list)))

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Copia del FUEC al Propietario'),
                'message': ' | '.join(parts) if parts else _('No se procesaron registros.'),
                'type': 'success' if (sent_list and not failed_list) else 'warning',
                'sticky': bool(skipped_list or failed_list),
            },
        }

    def action_activate(self):
        """Valida Adulto Acompañante (si es Escolar), activa el FUEC y envía copia automática al propietario."""
        self._validate_escolar_companion()
        res = super().action_activate()
        for rec in self:
            company = rec.company_id or self.env.company
            if getattr(company, 'fuec_auto_send_owner_copy', False):
                rec.action_send_owner_copy(silent=True)
        return res
