-- v2: four user roles (viewer < analyst < manager < admin)
ALTER TABLE app.app_users DROP CONSTRAINT IF EXISTS app_users_role_check;
ALTER TABLE app.app_users ADD CONSTRAINT app_users_role_check CHECK (role IN ('admin', 'manager', 'analyst', 'viewer'));
