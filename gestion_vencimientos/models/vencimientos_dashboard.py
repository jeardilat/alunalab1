# -*- coding: utf-8 -*-
import unicodedata

from odoo import api, fields, models


class GestionVencimientosDashboard(models.AbstractModel):
    """Servicio sin duplicación de tablas que arma en vivo la matriz y el PDF de Vehículos y Contactos."""
    _name = 'gestion.vencimientos.dashboard'
    _description = 'Servicio de Tablero Unificado de Vencimientos'

    # Prioridad numérica para identificar la alerta más grave de cada fila (menor = más urgente)
    SEVERITY_RANK = {
        'rojo': 1,
        'naranja': 2,
        'morado': 3,
        'verde': 4,
        'gris': 5,
        'no_aplica': 6,
    }

    ROLE_LABELS = {
        'conductor': 'Conductor',
        'propietario': 'Propietario',
        'propietario_conductor': 'Propietario Conductor',
        'adulto_acompanante': 'Adulto Acompañante',
        'administrativo': 'Administrativo',
    }

    STATE_LABELS = {
        'activo': 'Activo',
        'inactivo': 'Inactivo',
        'solicitud': 'Solicitud',
    }

    SPANISH_MONTHS = (
        'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
        'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
    )

    # -------------------------------------------------------------------------
    # UTILIDADES DE EVALUACIÓN DEL SEMÁFORO Y FECHAS
    # -------------------------------------------------------------------------
    def _normalize_text(self, value):
        """Normaliza texto en minúsculas y sin tildes para comparar nombres de documentos."""
        raw = str(value or '').strip().lower()
        return ''.join(
            ch for ch in unicodedata.normalize('NFD', raw)
            if unicodedata.category(ch) != 'Mn'
        )

    def _normalize_alnum(self, value):
        """Deja únicamente letras y números sin tildes para emparejar códigos de columnas."""
        return ''.join(ch for ch in self._normalize_text(value) if ch.isalnum())

    def _format_spanish_long_date(self, target_date):
        """Devuelve la fecha en español (ej: '11 de diciembre de 2026') sin depender del locale Linux."""
        month_name = self.SPANISH_MONTHS[target_date.month - 1]
        return f'{target_date.day:02d} de {month_name} de {target_date.year}'

    def _build_cell(self, exp_date, today, thresholds, applies=True, extra_label=''):
        """Construye el diccionario visual de una celda (texto, color semáforo, días y tooltip)."""
        if not applies:
            return {
                'text': 'No Aplica',
                'color': 'no_aplica',
                'days': None,
                'is_missing': False,
                'tooltip': f'{extra_label}: No Aplica' if extra_label else 'No Aplica',
            }
        if not exp_date:
            return {
                'text': 'Falta',
                'color': 'rojo',
                'days': -9999,
                'is_missing': True,
                'tooltip': f'{extra_label}: Falta registrar fecha' if extra_label else 'Falta registrar fecha',
            }

        delta = (exp_date - today).days
        formatted = exp_date.strftime('%d-%m-%Y')

        if delta <= 0:
            color = 'rojo'
            status_msg = 'Vence hoy' if delta == 0 else f'Vencido hace {abs(delta)} día(s)'
        elif delta <= thresholds['days_orange']:
            color = 'naranja'
            status_msg = f'Crítico: vence en {delta} día(s)'
        elif delta <= thresholds['days_purple']:
            color = 'morado'
            status_msg = f'Próximo: vence en {delta} día(s)'
        elif delta <= thresholds['days_green']:
            color = 'verde'
            status_msg = f'Vigente: vence en {delta} día(s)'
        else:
            color = 'gris'
            status_msg = f'Al día: vence en {delta} día(s)'

        tooltip = f'{extra_label} ({formatted}) · {status_msg}' if extra_label else f'{formatted} · {status_msg}'
        return {
            'text': formatted,
            'color': color,
            'days': delta,
            'is_missing': False,
            'tooltip': tooltip,
        }

    def _summarize_row_alerts(self, cells_dict):
        """Resume la peor alerta de la fila y cuántos documentos tiene en cada nivel."""
        counts = {'rojo': 0, 'naranja': 0, 'morado': 0, 'verde': 0, 'gris': 0, 'falta': 0}
        worst_color = 'gris'
        worst_rank = self.SEVERITY_RANK['gris']

        for cell in cells_dict.values():
            color = cell['color']
            if color in counts:
                counts[color] += 1
            if cell.get('is_missing'):
                counts['falta'] += 1
            rank = self.SEVERITY_RANK.get(color, 6)
            if color != 'no_aplica' and rank < worst_rank:
                worst_rank = rank
                worst_color = color

        return worst_color, counts

    # -------------------------------------------------------------------------
    # PUNTOS DE ENTRADA PARA OWL 3 Y REPORTE PDF
    # -------------------------------------------------------------------------
    @api.model
    def get_dashboard_data(self, only_active=True):
        """Devuelve en una sola llamada las matrices completas de Vehículos y Contactos."""
        today = fields.Date.context_today(self)
        thresholds = self.env['gestion.vencimientos.config'].get_active_thresholds()

        return {
            'today': today.strftime('%d-%m-%Y'),
            'config': thresholds,
            'vehicles': self._get_vehicles_matrix(today, thresholds, only_active=only_active),
            'contacts': self._get_contacts_matrix(today, thresholds, only_active=only_active),
        }

    @api.model
    def action_print_pdf(
        self,
        tab='vehicles',
        only_active=True,
        search_query='',
        contrato_filter='',
        supervisor_filter='',
        role_filter='',
        status_filter='all',
        selected_doc_codes=None,
        record_ids=None,
    ):
        """Dispara el PDF horizontal respetando filtros activos, filas visibles y documentos marcados."""
        report_data = {
            'tab': tab,
            'only_active': bool(only_active),
            'search_query': search_query or '',
            'contrato_filter': contrato_filter or '',
            'supervisor_filter': supervisor_filter or '',
            'role_filter': role_filter or '',
            'status_filter': status_filter or 'all',
            'selected_doc_codes': selected_doc_codes,
            'record_ids': record_ids,
        }
        return self.env.ref('gestion_vencimientos.action_report_vencimientos_matrix').report_action(
            self.env.company,
            data=report_data,
        )

    @api.model
    def get_pdf_report_data(
        self,
        tab='vehicles',
        only_active=True,
        search_query='',
        contrato_filter='',
        supervisor_filter='',
        role_filter='',
        status_filter='all',
        selected_doc_codes=None,
        record_ids=None,
    ):
        """Filtra filas y columnas seleccionadas y agrupa por Supervisor y Proyecto para el informe PDF."""
        today = fields.Date.context_today(self)
        thresholds = self.env['gestion.vencimientos.config'].get_active_thresholds()
        is_vehicles = (tab != 'contacts')

        # Si llegan IDs exactos desde la vista XML nativa, cargamos sin limitar a only_active para respetarlos
        fetch_only_active = False if record_ids is not None else only_active
        matrix = (
            self._get_vehicles_matrix(today, thresholds, only_active=fetch_only_active)
            if is_vehicles
            else self._get_contacts_matrix(today, thresholds, only_active=fetch_only_active)
        )

        # 1. Filtrar columnas según las casillas de documentos seleccionadas por el usuario
        columns = matrix['columns']
        if selected_doc_codes is not None:
            allowed_keys = {self._normalize_alnum(code) for code in selected_doc_codes}
            columns = [
                col for col in columns
                if (
                    self._normalize_alnum(col.get('label')) in allowed_keys
                    or self._normalize_alnum(col.get('key')) in allowed_keys
                    or self._normalize_alnum(col.get('full_name')) in allowed_keys
                )
            ]

        active_col_keys = [c['key'] for c in columns]

        # 2. Filtrar filas por IDs explícitos (desde vista XML) o por filtros del tablero JS
        query_norm = self._normalize_text(search_query)
        allowed_ids = set(record_ids) if record_ids is not None else None

        filtered_rows = []
        for row in matrix['rows']:
            if allowed_ids is not None:
                if row['id'] not in allowed_ids:
                    continue
            else:
                if query_norm and query_norm not in (row.get('search_blob') or ''):
                    continue
                if contrato_filter and row.get('contrato') != contrato_filter:
                    continue
                if supervisor_filter and row.get('supervisor') != supervisor_filter:
                    continue
                if not is_vehicles and role_filter and row.get('role') != role_filter:
                    continue
                if status_filter and status_filter != 'all':
                    # Evalúa el estado semáforo únicamente sobre las columnas marcadas
                    selected_cells = {
                        k: row['cells'][k]
                        for k in active_col_keys
                        if k in row.get('cells', {})
                    }
                    worst_color, alert_counts = self._summarize_row_alerts(selected_cells)
                    if status_filter == 'al_dia':
                        if worst_color != 'gris':
                            continue
                    elif (alert_counts.get(status_filter, 0) or 0) <= 0:
                        continue
            filtered_rows.append(row)

        # 3. Ordenar por Supervisor -> Proyecto -> Placa / Contacto
        filtered_rows.sort(
            key=lambda r: (
                (r.get('supervisor') or 'Sin Supervisor').lower(),
                (r.get('contrato') or 'Sin Contrato').lower(),
                (r.get('primary_label') or '').lower(),
            )
        )

        # 4. Agrupar por Proyecto conservando el orden de Supervisor (una hoja por proyecto)
        groups_map = {}
        ordered_groups = []
        for row in filtered_rows:
            proj_name = row.get('contrato') or 'Sin Contrato'
            sup_name = row.get('supervisor') or 'N/A'
            if proj_name not in groups_map:
                group_entry = {
                    'contrato': proj_name,
                    'supervisor': sup_name,
                    'rows': [],
                }
                groups_map[proj_name] = group_entry
                ordered_groups.append(group_entry)
            else:
                if groups_map[proj_name]['supervisor'] == 'N/A' and sup_name != 'N/A':
                    groups_map[proj_name]['supervisor'] = sup_name
            groups_map[proj_name]['rows'].append(row)

        fixed_cols = 3 if is_vehicles else 5

        return {
            'is_vehicles': is_vehicles,
            'today_long': self._format_spanish_long_date(today),
            'report_subtitle': (
                'Informe de documentos vencidos o por vencer de VEHÍCULOS'
                if is_vehicles
                else 'Informe de documentos vencidos o por vencer de CONTACTOS Y CONDUCTORES'
            ),
            'config': thresholds,
            'columns': columns,
            'total_colspan': fixed_cols + len(columns),
            'groups': ordered_groups,
        }

    # -------------------------------------------------------------------------
    # 1. MATRIZ DINÁMICA DE VEHÍCULOS (gestion.vehiculo + fuec.fuec)
    # -------------------------------------------------------------------------
    def _get_vehicles_matrix(self, today, thresholds, only_active=True):
        """Construye columnas dinámicas y filas de vencimientos para todos los vehículos."""
        Expediente = self.env['gestion.vehiculo']
        VehDoc = self.env['gestion.vehiculo.documento']
        doc_type_model_name = VehDoc._fields['doc_type_id'].comodel_name
        VehDocType = self.env[doc_type_model_name]

        dt_domain = [('active', '=', True)] if 'active' in VehDocType._fields else []
        dt_order = 'sequence asc, name asc' if 'sequence' in VehDocType._fields else 'name asc'
        doc_types = VehDocType.search(dt_domain, order=dt_order)

        columns = []
        existing_norm_names = set()
        for dt in doc_types:
            raw_code = getattr(dt, 'code', False) or ''
            label = (raw_code or dt.name or '').strip().upper()
            norm = self._normalize_text(f'{raw_code} {dt.name}')
            existing_norm_names.add(norm)
            columns.append({
                'key': f'doc_{dt.id}',
                'label': label,
                'full_name': dt.name or label,
            })

        has_convenio_col = any('convenio' in n for n in existing_norm_names)
        has_fuec_col = any('fuec' in n for n in existing_norm_names)
        has_lic_col = any('licencia' in n for n in existing_norm_names)

        if not has_convenio_col:
            columns.append({'key': 'special_convenio', 'label': 'CONVENIO', 'full_name': 'Convenio Empresarial'})
        if not has_fuec_col:
            columns.append({'key': 'special_fuec', 'label': 'FUEC', 'full_name': 'Extracto FUEC Vigente'})
        if not has_lic_col:
            columns.append({'key': 'special_lic1', 'label': 'LICENCIA 1', 'full_name': 'Licencia Conductor 1'})

        exp_domain = [('state', '=', 'activo')] if only_active else []
        expedientes = Expediente.search(exp_domain, order='license_plate asc, id asc')
        exp_ids = expedientes.ids

        docs_by_exp = {}
        if exp_ids:
            all_docs = VehDoc.search([
                ('expediente_id', 'in', exp_ids),
                ('active', '=', True),
            ], order='expiration_date desc, id desc')
            for doc in all_docs:
                exp_map = docs_by_exp.setdefault(doc.expediente_id.id, {})
                if doc.doc_type_id.id not in exp_map:
                    exp_map[doc.doc_type_id.id] = doc

        fuec_by_exp = {}
        if exp_ids and 'fuec.fuec' in self.env:
            fuecs = self.env['fuec.fuec'].search([
                ('expediente_id', 'in', exp_ids),
                ('state', 'in', ('active', 'expired')),
                ('expiration_date', '!=', False),
            ], order='expiration_date desc, id desc')
            for fuec in fuecs:
                eid = fuec.expediente_id.id
                prev = fuec_by_exp.get(eid)
                if not prev or (fuec.state == 'active' and prev.state != 'active'):
                    fuec_by_exp[eid] = fuec

        driver_partner_ids = expedientes.mapped('driver_1_id').ids
        contact_lic_by_partner = {}
        if driver_partner_ids:
            contacts = self.env['gestion.contacto'].search([
                ('partner_id', 'in', driver_partner_ids),
                ('license_expiration_date', '!=', False),
            ])
            for c in contacts:
                contact_lic_by_partner[c.partner_id.id] = c.license_expiration_date

        rows = []
        contratos_set = set()
        supervisors_set = set()

        for exp in expedientes:
            exp_docs = docs_by_exp.get(exp.id, {})
            cells = {}

            for dt in doc_types:
                doc_rec = exp_docs.get(dt.id)
                key = f'doc_{dt.id}'
                if doc_rec:
                    cells[key] = self._build_cell(
                        doc_rec.expiration_date,
                        today,
                        thresholds,
                        applies=True,
                        extra_label=dt.name,
                    )
                else:
                    cells[key] = self._build_cell(
                        False,
                        today,
                        thresholds,
                        applies=False,
                        extra_label=dt.name,
                    )

            if not has_convenio_col:
                has_agr = bool(getattr(exp, 'has_agreement', False))
                agr_end = getattr(exp, 'agreement_end_date', False)
                cells['special_convenio'] = self._build_cell(
                    agr_end,
                    today,
                    thresholds,
                    applies=has_agr,
                    extra_label='Convenio Empresarial',
                )

            if not has_fuec_col:
                fuec_rec = fuec_by_exp.get(exp.id)
                cells['special_fuec'] = self._build_cell(
                    fuec_rec.expiration_date if fuec_rec else False,
                    today,
                    thresholds,
                    applies=True,
                    extra_label='FUEC',
                )

            if not has_lic_col:
                lic_date = getattr(exp, 'driver_1_license_expiration', False)
                if not lic_date and exp.driver_1_id:
                    lic_date = contact_lic_by_partner.get(exp.driver_1_id.id, False)
                driver_name = exp.driver_1_id.name if exp.driver_1_id else 'Conductor 1'
                cells['special_lic1'] = self._build_cell(
                    lic_date,
                    today,
                    thresholds,
                    applies=True,
                    extra_label=f'Licencia ({driver_name})',
                )

            worst_color, alert_counts = self._summarize_row_alerts(cells)

            vehicle_class = exp.vehicle_class_id.name if ('vehicle_class_id' in exp._fields and exp.vehicle_class_id) else ''
            vehicle_category = ''
            if exp.vehicle_id and 'category_id' in exp.vehicle_id._fields and exp.vehicle_id.category_id:
                vehicle_category = exp.vehicle_id.category_id.name
            elif 'body_type_id' in exp._fields and exp.body_type_id:
                vehicle_category = exp.body_type_id.name

            project_name = exp.contrato_id.name if exp.contrato_id else ''
            supervisor_name = exp.supervisor_id.name if exp.supervisor_id else ''
            if project_name:
                contratos_set.add(project_name)
            if supervisor_name:
                supervisors_set.add(supervisor_name)

            rows.append({
                'id': exp.id,
                'model': 'gestion.vehiculo',
                'primary_label': exp.license_plate or exp.display_name or f'Vehículo #{exp.id}',
                'state': exp.state or '',
                'state_label': self.STATE_LABELS.get(exp.state, exp.state or ''),
                'category': vehicle_category,
                'vehicle_class': vehicle_class,
                'driver_name': exp.driver_1_id.name if exp.driver_1_id else '',
                'contrato': project_name,
                'supervisor': supervisor_name,
                'nearest_date': exp.nearest_expiration_date.strftime('%d-%m-%Y') if exp.nearest_expiration_date else '',
                'nearest_label': exp.nearest_expiration_label or '',
                'worst_color': worst_color,
                'alert_counts': alert_counts,
                'cells': cells,
                'search_blob': self._normalize_text(
                    f"{exp.license_plate or ''} {vehicle_category} {vehicle_class} "
                    f"{project_name} {supervisor_name} {exp.driver_1_id.name if exp.driver_1_id else ''}"
                ),
            })

        return {
            'columns': columns,
            'rows': rows,
            'contratos': sorted(contratos_set),
            'supervisors': sorted(supervisors_set),
        }

    # -------------------------------------------------------------------------
    # 2. MATRIZ DINÁMICA DE CONTACTOS Y CONDUCTORES (gestion.contacto)
    # -------------------------------------------------------------------------
    def _get_contacts_matrix(self, today, thresholds, only_active=True):
        """Construye columnas dinámicas y filas de vencimientos para Conductores y Contactos."""
        Contacto = self.env['gestion.contacto']
        ConDoc = self.env['gestion.contacto.documento']
        ConDocType = self.env['gestion.contacto.documento.tipo']

        doc_types = ConDocType.search([('active', '=', True)], order='sequence asc, name asc')
        columns = [
            {
                'key': f'doc_{dt.id}',
                'label': (dt.code or dt.name or '').strip().upper(),
                'full_name': dt.name or dt.code,
            }
            for dt in doc_types
        ]

        c_domain = [('state', '=', 'activo')] if only_active else []
        contactos = Contacto.search(c_domain, order='name asc, id asc')
        c_ids = contactos.ids

        docs_by_contact = {}
        if c_ids:
            all_docs = ConDoc.search([
                ('contacto_id', 'in', c_ids),
                ('active', '=', True),
            ], order='expiration_date desc, id desc')
            for doc in all_docs:
                c_map = docs_by_contact.setdefault(doc.contacto_id.id, {})
                if doc.doc_type_id.id not in c_map:
                    c_map[doc.doc_type_id.id] = doc

        rows = []
        contratos_set = set()
        supervisors_set = set()
        roles_set = set()

        for c in contactos:
            c_docs = docs_by_contact.get(c.id, {})
            cells = {}

            for dt in doc_types:
                key = f'doc_{dt.id}'
                is_license = (dt.code or '').strip().upper() == 'LIC'
                doc_rec = c_docs.get(dt.id)

                if is_license and c.role_type == 'adulto_acompanante':
                    cells[key] = self._build_cell(
                        False, today, thresholds, applies=False, extra_label=dt.name
                    )
                elif doc_rec:
                    exp_date = doc_rec.expiration_date
                    if is_license and not exp_date and c.license_expiration_date:
                        exp_date = c.license_expiration_date
                    cells[key] = self._build_cell(
                        exp_date, today, thresholds, applies=True, extra_label=dt.name
                    )
                elif is_license and c.role_type in ('conductor', 'propietario_conductor') and c.license_expiration_date:
                    cells[key] = self._build_cell(
                        c.license_expiration_date, today, thresholds, applies=True, extra_label=dt.name
                    )
                else:
                    cells[key] = self._build_cell(
                        False, today, thresholds, applies=False, extra_label=dt.name
                    )

            worst_color, alert_counts = self._summarize_row_alerts(cells)

            role_label = self.ROLE_LABELS.get(c.role_type, c.role_type or '')
            project_name = c.vehicle_contrato_id.name if c.vehicle_contrato_id else ''
            supervisor_name = c.expediente_id.supervisor_id.name if (c.expediente_id and c.expediente_id.supervisor_id) else ''
            plate = c.license_plate or ''

            if project_name:
                contratos_set.add(project_name)
            if supervisor_name:
                supervisors_set.add(supervisor_name)
            if role_label:
                roles_set.add(role_label)

            rows.append({
                'id': c.id,
                'model': 'gestion.contacto',
                'primary_label': c.name or f'Contacto #{c.id}',
                'vat': c.vat or '',
                'phone': c.phone or '',
                'role': role_label,
                'plate': plate,
                'state': c.state or '',
                'state_label': self.STATE_LABELS.get(c.state, c.state or ''),
                'contrato': project_name,
                'supervisor': supervisor_name,
                'nearest_date': c.nearest_expiration_date.strftime('%d-%m-%Y') if c.nearest_expiration_date else '',
                'nearest_label': c.nearest_expiration_label or '',
                'worst_color': worst_color,
                'alert_counts': alert_counts,
                'cells': cells,
                'search_blob': self._normalize_text(
                    f"{c.name or ''} {c.vat or ''} {c.phone or ''} {plate} {role_label} {project_name} {supervisor_name}"
                ),
            })

        return {
            'columns': columns,
            'rows': rows,
            'contratos': sorted(contratos_set),
            'supervisors': sorted(supervisors_set),
            'roles': sorted(roles_set),
        }
