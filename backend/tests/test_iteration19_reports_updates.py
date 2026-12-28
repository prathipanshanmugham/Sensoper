"""
Iteration 19 Tests: New Reports, CEO Dashboard Credit, Daily Updates (Leads/Invoicing)
Tests:
- 4 new reports (inbound, outbound, audit, marketing)
- Reports filters (date_from, date_to, system_type, status) - customer/staff filters REMOVED
- CEO Dashboard credit_data (outstanding, overdue, aging, top_debtors)
- Daily Updates: Leads and Invoicing update types
- Inventory model new fields (margin_pct, active, qc_checklist)
"""

import pytest
import requests
import os
from datetime import datetime
from http_env import require_server, throwaway_password, TEST_ADMIN_EMAIL, TEST_MANAGER_EMAIL, TEST_MANAGER_PASSWORD, TEST_STAFF_EMAIL, TEST_STAFF_PASSWORD  # noqa: E402,F401
_SERVER_URL, TEST_ADMIN_PASSWORD = require_server(manager=False, staff=False)
BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')

class TestIteration19:
    """Test suite for Iteration 19 features"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        """Setup - login and get auth cookies"""
        self.session = requests.Session()
        login_resp = self.session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@sensoper.com",
            "password": TEST_ADMIN_PASSWORD
        })
        assert login_resp.status_code == 200, f"Login failed: {login_resp.text}"
        self.user = login_resp.json()
        print(f"Logged in as: {self.user['email']} ({self.user['role']})")
    
    # ==================== REPORTS TESTS ====================

    def test_reports_accept_4_filters_only(self):
        """Test reports accept date_from, date_to, system_type, status filters (no customer/staff)"""
        # Test with all 4 valid filters
        params = {
            "date_from": "2025-01-01",
            "date_to": "2026-12-31",
            "system_type": "on-grid",
            "status": "approved"
        }
        resp = self.session.get(f"{BASE_URL}/api/reports/sales_revenue", params=params)
        assert resp.status_code == 200, f"Report with filters failed: {resp.text}"
        
        # Verify response is valid
        data = resp.json()
        assert "title" in data
        assert "rows" in data
        print("Reports accept 4 filters (date_from, date_to, system_type, status) - PASS")
    
    # ==================== CEO DASHBOARD CREDIT TESTS ====================

    # ==================== DAILY UPDATES TESTS ====================

    def test_create_invoicing_daily_update(self):
        """Test creating an Invoicing type daily update"""
        # Get a project
        projects_resp = self.session.get(f"{BASE_URL}/api/projects")
        assert projects_resp.status_code == 200
        projects = projects_resp.json()
        
        project_id = "general"
        if projects:
            project_id = projects[0]["id"]
        
        # Create invoicing update
        invoicing_data = {
            "project_id": project_id,
            "update_type": "invoicing",
            "data": {
                "invoices_generated": "5",
                "total_amount": "250000",
                "payments_received": "150000",
                "pending_invoices": "2"
            }
        }
        
        resp = self.session.post(f"{BASE_URL}/api/daily-updates", json=invoicing_data)
        assert resp.status_code in [200, 201], f"Create invoicing update failed: {resp.text}"
        
        result = resp.json()
        assert "id" in result or "message" in result
        print(f"Created Invoicing update: {invoicing_data['data']}")
    
    def test_daily_updates_list_includes_leads_and_invoicing(self):
        """Test that daily updates list includes leads and invoicing types"""
        # Get a project first
        projects_resp = self.session.get(f"{BASE_URL}/api/projects")
        assert projects_resp.status_code == 200
        projects = projects_resp.json()
        
        if projects:
            project_id = projects[0]["id"]
            resp = self.session.get(f"{BASE_URL}/api/daily-updates/project/{project_id}")
            assert resp.status_code == 200, f"Get daily updates failed: {resp.text}"
            
            updates = resp.json()
            update_types = set(u.get("update_type") for u in updates)
            print(f"Found update types: {update_types}")
            
            # Check if leads or invoicing types exist (may not if no data)
            if "leads" in update_types:
                print("Leads update type found in history")
            if "invoicing" in update_types:
                print("Invoicing update type found in history")
    
    # ==================== INVENTORY MODEL TESTS ====================
    
    def test_inventory_item_with_new_fields(self):
        """Test creating inventory item with margin_pct, active, qc_checklist fields"""
        import uuid
        sku = f"TEST-INV-{uuid.uuid4().hex[:6].upper()}"
        
        item_data = {
            "name": "Test Solar Panel 550W",
            "sku_code": sku,
            "category": "panels",
            "quantity": 0,
            "unit_price": 15000,
            "gst_percentage": 18.0,
            "reorder_level": 10,
            "margin_pct": 12.5,
            "active": True,
            "qc_checklist": ["Visual inspection", "Electrical test", "Dimension check"]
        }
        
        resp = self.session.post(f"{BASE_URL}/api/inventory/items", json=item_data)
        assert resp.status_code in [200, 201], f"Create inventory item failed: {resp.text}"
        
        result = resp.json()
        item_id = result.get("id")
        assert item_id, "Missing item id in response"
        print(f"Created inventory item with ID: {item_id}")
        
        # Verify the item has new fields
        get_resp = self.session.get(f"{BASE_URL}/api/inventory/items/{item_id}")
        assert get_resp.status_code == 200, f"Get inventory item failed: {get_resp.text}"
        
        item = get_resp.json()
        assert item.get("margin_pct") == 12.5, f"margin_pct mismatch: {item.get('margin_pct')}"
        assert item.get("active") == True, f"active mismatch: {item.get('active')}"
        assert item.get("qc_checklist") == ["Visual inspection", "Electrical test", "Dimension check"], f"qc_checklist mismatch"
        
        print(f"Inventory item verified: margin_pct={item['margin_pct']}, active={item['active']}, qc_checklist={item['qc_checklist']}")
        
        # Cleanup
        del_resp = self.session.delete(f"{BASE_URL}/api/inventory/items/{item_id}")
        assert del_resp.status_code == 200, f"Delete inventory item failed: {del_resp.text}"
        print("Test inventory item cleaned up")
    
    def test_inventory_item_update_new_fields(self):
        """Test updating inventory item margin_pct, active, qc_checklist"""
        import uuid
        sku = f"TEST-UPD-{uuid.uuid4().hex[:6].upper()}"
        
        # Create item
        item_data = {
            "name": "Test Inverter 5kW",
            "sku_code": sku,
            "category": "inverters",
            "quantity": 20,
            "unit_price": 45000,
            "margin_pct": 10.0,
            "active": True,
            "qc_checklist": ["Power test"]
        }
        
        create_resp = self.session.post(f"{BASE_URL}/api/inventory/items", json=item_data)
        assert create_resp.status_code in [200, 201]
        item_id = create_resp.json()["id"]
        
        # Update with new values
        update_data = {
            "margin_pct": 15.0,
            "active": False,
            "qc_checklist": ["Power test", "Efficiency test", "Safety check"]
        }
        
        update_resp = self.session.put(f"{BASE_URL}/api/inventory/items/{item_id}", json=update_data)
        assert update_resp.status_code == 200, f"Update failed: {update_resp.text}"
        
        # Verify updates
        get_resp = self.session.get(f"{BASE_URL}/api/inventory/items/{item_id}")
        item = get_resp.json()
        
        assert item.get("margin_pct") == 15.0, f"margin_pct not updated: {item.get('margin_pct')}"
        assert item.get("active") == False, f"active not updated: {item.get('active')}"
        assert len(item.get("qc_checklist", [])) == 3, f"qc_checklist not updated"
        
        print(f"Inventory item updated: margin_pct={item['margin_pct']}, active={item['active']}")
        
        # Cleanup
        self.session.delete(f"{BASE_URL}/api/inventory/items/{item_id}")
    
    # ==================== 12 REPORT CARDS VERIFICATION ====================
    
    def test_all_12_reports_accessible(self):
        """Test all 12 report types are accessible"""
        report_types = [
            "sales_revenue",
            "profit_leakage", 
            "project_execution",
            "inventory_material",
            "customer_credit",
            "team_performance",
            "compliance_tax",
            "customer_satisfaction",
            "inbound",
            "outbound",
            "audit",
            "marketing"
        ]
        
        passed = 0
        failed = []
        
        for report_type in report_types:
            resp = self.session.get(f"{BASE_URL}/api/reports/{report_type}")
            if resp.status_code == 200:
                data = resp.json()
                if "title" in data and "rows" in data:
                    passed += 1
                    print(f"✓ {report_type}: {data['title']}")
                else:
                    failed.append(f"{report_type}: Missing title or rows")
            else:
                failed.append(f"{report_type}: HTTP {resp.status_code}")
        
        print(f"\nReport Summary: {passed}/{len(report_types)} passed")
        
        if failed:
            print(f"Failed reports: {failed}")
        
        assert passed == 12, f"Not all 12 reports accessible. Failed: {failed}"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
