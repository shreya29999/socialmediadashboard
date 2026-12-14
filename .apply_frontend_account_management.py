from pathlib import Path
import sys

ROOT = Path(r"C:\Users\Piyush Rai\Desktop\SocialDesk_React_Frontend\src\features\superadmin")


def require(text, needle, file_name):
    if needle not in text:
        raise RuntimeError(f"Could not find expected anchor in {file_name}: {needle[:80]!r}")


api_path = ROOT / "api.js"
api = api_path.read_text(encoding="utf-8")
anchor = "    listAllPosts: b.query({"
require(api, anchor, api_path.name)
api = api.replace(anchor, """    setAccountStatus: b.mutation({
      query: ({ userId, is_active }) => ({
        url: `/superadmin/users/${userId}/status`, method: 'PATCH', body: { is_active },
      }),
      invalidatesTags: ['AdminUser', 'Organization'],
    }),
    setAccountRole: b.mutation({
      query: ({ userId, role }) => ({
        url: `/superadmin/users/${userId}/role`, method: 'PATCH', body: { role },
      }),
      invalidatesTags: ['AdminUser', 'Organization'],
    }),
    deleteAccount: b.mutation({
      query: (userId) => ({ url: `/superadmin/users/${userId}`, method: 'DELETE' }),
      invalidatesTags: ['AdminUser', 'Organization'],
    }),

""" + anchor, 1)
export_anchor = "} = superadminApi;"
require(api, export_anchor, api_path.name)
api = api.replace(export_anchor, """  useSetAccountStatusMutation,
  useSetAccountRoleMutation,
  useDeleteAccountMutation,
""" + export_anchor, 1)

table_path = ROOT / "components" / "AllUsersTable.jsx"
table = table_path.read_text(encoding="utf-8")
table = table.replace("  ChevronRight,\n} from 'lucide-react';", """  ChevronRight,
  Eye,
  Power,
  ShieldPlus,
  ShieldMinus,
  Trash2,
  X,
} from 'lucide-react';""", 1)
table = table.replace("import { useListAllUsersQuery } from '../api.js';", """import {
  useDeleteAccountMutation,
  useListAllUsersQuery,
  useSetAccountRoleMutation,
  useSetAccountStatusMutation,
} from '../api.js';""", 1)
state_anchor = "  const [roleFilter, setRoleFilter] = useState('all');"
require(table, state_anchor, table_path.name)
table = table.replace(state_anchor, state_anchor + """
  const [selectedUser, setSelectedUser] = useState(null);
  const [actionError, setActionError] = useState('');
  const [setAccountStatus, statusMutation] = useSetAccountStatusMutation();
  const [setAccountRole, roleMutation] = useSetAccountRoleMutation();
  const [deleteAccount, deleteMutation] = useDeleteAccountMutation();
  const actionPending = statusMutation.isLoading || roleMutation.isLoading || deleteMutation.isLoading;

  const changeStatus = async (user) => {
    setActionError('');
    try {
      await setAccountStatus({ userId: user.id, is_active: !user.is_active }).unwrap();
    } catch (error) {
      setActionError(error?.data?.detail || 'Could not update account status.');
    }
  };

  const changeRole = async (user, role) => {
    const action = role === 'admin' ? 'upgrade this account to Admin' : 'downgrade this Admin to User';
    if (!window.confirm(`Are you sure you want to ${action}? The account will need to sign in again.`)) return;
    setActionError('');
    try {
      await setAccountRole({ userId: user.id, role }).unwrap();
    } catch (error) {
      setActionError(error?.data?.detail || 'Could not change account role.');
    }
  };

  const removeAccount = async (user) => {
    if (!window.confirm(`Delete ${user.email}? This permanently removes the account and its related records.`)) return;
    setActionError('');
    try {
      await deleteAccount(user.id).unwrap();
      if (selectedUser?.id === user.id) setSelectedUser(null);
    } catch (error) {
      setActionError(error?.data?.detail || 'Could not delete account.');
    }
  };
""", 1)
role_anchor = "    {\n      key: 'managed_by',"
require(table, role_anchor, table_path.name)
table = table.replace(role_anchor, """    {
      key: 'status', title: 'Account Status', width: 130,
      render: (user) => (
        <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${user.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>
          {user.is_active ? 'Active' : 'Inactive'}
        </span>
      ),
    },
    {
      key: 'registered', title: 'Registered', width: 150,
      render: (user) => user.created_at
        ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(parseServerDate(user.created_at))
        : 'Unknown',
    },

""" + role_anchor, 1)
columns_start = table.index("  const columns = [")
columns_end = table.index("\n  ];", columns_start)
table = table[:columns_end] + """
    {
      key: 'actions', title: 'Available Actions', minWidth: 340,
      render: (user) => (
        <div className="flex flex-wrap items-center gap-1.5">
          <button type="button" onClick={() => setSelectedUser(user)} className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50"><Eye size={14} /> Details</button>
          <button type="button" disabled={actionPending} onClick={() => changeStatus(user)} className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"><Power size={14} /> {user.is_active ? 'Deactivate' : 'Activate'}</button>
          {user.role === 'user' ? (
            <button type="button" disabled={actionPending} onClick={() => changeRole(user, 'admin')} className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-semibold text-amber-700 hover:bg-amber-50 disabled:opacity-50"><ShieldPlus size={14} /> Upgrade</button>
          ) : (
            <button type="button" disabled={actionPending} onClick={() => changeRole(user, 'user')} className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"><ShieldMinus size={14} /> Downgrade</button>
          )}
          <button type="button" disabled={actionPending} onClick={() => removeAccount(user)} className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50"><Trash2 size={14} /> Delete</button>
        </div>
      ),
    },""" + table[columns_end:]
section_anchor = "    >\n\n      {/* Summary Header */}"
require(table, section_anchor, table_path.name)
table = table.replace(section_anchor, """    >
      {actionError && <Alert tone="danger" title="Account action failed">{actionError}</Alert>}

      {/* Summary Header */}""", 1)
end_anchor = "    </section>\n  );\n}"
require(table, end_anchor, table_path.name)
table = table.replace(end_anchor, """      {selectedUser && (
        <div className="fixed inset-0 z-[100] grid place-items-center bg-slate-950/40 p-4" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectedUser(null); }}>
          <section role="dialog" aria-modal="true" aria-labelledby="account-detail-title" className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-4">
              <div><h3 id="account-detail-title" className="text-lg font-bold text-slate-900">Account details</h3><p className="mt-1 text-sm text-slate-500">{selectedUser.name || selectedUser.email}</p></div>
              <button type="button" aria-label="Close account details" onClick={() => setSelectedUser(null)} className="rounded-lg p-2 text-slate-500 hover:bg-slate-100"><X size={18} /></button>
            </div>
            <dl className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div><dt className="text-xs font-semibold uppercase text-slate-500">Email</dt><dd className="mt-1 break-all text-sm text-slate-900">{selectedUser.email}</dd></div>
              <div><dt className="text-xs font-semibold uppercase text-slate-500">Role</dt><dd className="mt-1 text-sm text-slate-900">{selectedUser.role}</dd></div>
              <div><dt className="text-xs font-semibold uppercase text-slate-500">Status</dt><dd className="mt-1 text-sm text-slate-900">{selectedUser.is_active ? 'Active' : 'Inactive'}</dd></div>
              <div><dt className="text-xs font-semibold uppercase text-slate-500">Registered</dt><dd className="mt-1 text-sm text-slate-900">{selectedUser.created_at ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(parseServerDate(selectedUser.created_at)) : 'Unknown'}</dd></div>
              <div><dt className="text-xs font-semibold uppercase text-slate-500">Posts</dt><dd className="mt-1 text-sm text-slate-900">{selectedUser.total_posts ?? 0}</dd></div>
              <div><dt className="text-xs font-semibold uppercase text-slate-500">Social accounts</dt><dd className="mt-1 text-sm text-slate-900">{selectedUser.connected_platforms?.length ?? 0}</dd></div>
            </dl>
          </section>
        </div>
      )}

    </section>
  );
}""", 1)

if "--dry-run" in sys.argv:
    print("Frontend changes validated; no external files were written.")
else:
    api_path.write_text(api, encoding="utf-8")
    table_path.write_text(table, encoding="utf-8")
    print("Updated Superadmin account management frontend files.")
